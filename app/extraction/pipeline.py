"""Document Intelligence Agent : graphe LangGraph de traitement d'un document.

load_content -> classify -> parse -> [llm_refine] -> finalize
Décisions : outil de lecture (PDF natif / OCR / tableur), type de document (règles puis LLM),
recours au LLM seulement si les règles échouent.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TypedDict
from pydantic import ValidationError
from langgraph.graph import END, START, StateGraph

from app.extraction import llm_client
from app.extraction.classifier import INVOICE, classify_text, resolve_invoice_direction
from app.extraction.content import RawContent, read_image, read_pdf
from app.extraction.errors import ExtractionError, LlmError
from app.extraction.parsers import (
    ParseOutcome, amounts_in, check_totals, iter_dates, norm, parse_amount,
    parse_expense_receipt, parse_invoice, parse_payment_receipt, parse_statement_lines,
)
from app.extraction.schemas import (
    ExpenseReceiptData, InvoiceData, PaymentReceiptData, TransactionsData,
)
from app.extraction.settings import ExtractionSettings
from app.extraction.tabular import parse_transactions, read_tabular_rows
from app.models.document import DocumentType as T

SCHEMA_VERSION = 1
INVOICES = {T.SUPPLIER_INVOICE.value, T.CUSTOMER_INVOICE.value}
TABULAR_TYPES = {T.BANK_STATEMENT.value, T.EXCEL_TRANSACTIONS.value}
DATE_FIELDS = {"invoice_date", "due_date", "payment_date", "expense_date"}
AMOUNT_FIELDS = {"total_ht", "tax", "stamp_duty", "total_ttc", "amount"}

_INVOICE_LLM = {
    "invoice_number": "invoice number exactly as printed",
    "invoice_date": "invoice date",
    "due_date": "payment due date",
    "total_ht": "total excluding tax",
    "tax": "total VAT amount",
    "total_ttc": "total including tax",
}
LLM_SCHEMA = {
    T.SUPPLIER_INVOICE.value: {"supplier": "name of the company that ISSUED the invoice", **_INVOICE_LLM},
    T.CUSTOMER_INVOICE.value: {"customer": "name of the customer being billed", **_INVOICE_LLM},
    T.PAYMENT_RECEIPT.value: {
        "reference": "receipt number", "payment_date": "payment date",
        "amount": "amount paid", "counterparty": "name of the payer or beneficiary"},
    T.EXPENSE_RECEIPT.value: {
        "merchant": "merchant name", "expense_date": "date of the purchase", "amount": "total amount paid"},
}
CRITICAL = {
    T.SUPPLIER_INVOICE.value: ("invoice_number", "supplier", "invoice_date", "total_ttc"),
    T.CUSTOMER_INVOICE.value: ("invoice_number", "customer", "invoice_date", "total_ttc"),
    T.PAYMENT_RECEIPT.value: ("amount", "payment_date"),
    T.EXPENSE_RECEIPT.value: ("amount", "expense_date"),
}
WEIGHTS = {
    T.SUPPLIER_INVOICE.value: {"invoice_number": .15, "supplier": .15, "invoice_date": .15,
                               "due_date": .10, "total_ht": .10, "tax": .10, "total_ttc": .25},
    T.CUSTOMER_INVOICE.value: {"invoice_number": .15, "customer": .15, "invoice_date": .15,
                               "due_date": .10, "total_ht": .10, "tax": .10, "total_ttc": .25},
    T.PAYMENT_RECEIPT.value: {"amount": .4, "payment_date": .3, "counterparty": .2, "reference": .1},
    T.EXPENSE_RECEIPT.value: {"amount": .5, "expense_date": .3, "merchant": .2},
}
MODELS = {
    T.SUPPLIER_INVOICE.value: InvoiceData, T.CUSTOMER_INVOICE.value: InvoiceData,
    T.PAYMENT_RECEIPT.value: PaymentReceiptData, T.EXPENSE_RECEIPT.value: ExpenseReceiptData,
    T.BANK_STATEMENT.value: TransactionsData, T.EXCEL_TRANSACTIONS.value: TransactionsData,
}


@dataclass
class ExtractionRequest:
    path: Path
    file_kind: str            # PDF | IMAGE | EXCEL | CSV
    document_type: str        # UNKNOWN si l'utilisateur n'a rien choisi
    company_name: str = ""
    company_tax_id: str | None = None
    currency: str = "TND"


@dataclass
class ExtractionResult:
    document_type: str
    data: dict
    confidence: float
    meta: dict = field(default_factory=dict)


class PipelineState(TypedDict, total=False):
    request: ExtractionRequest
    settings: ExtractionSettings
    content: RawContent | None
    rows: list | None
    doc_type: str
    classification: str
    fields: dict
    quality: float | None
    warnings: list
    llm_filled: list
    llm_used: bool
    result: ExtractionResult
    trace: list


# --------------------------------------------------------------------------- helpers
def _t(state, label: str) -> list:
    return list(state.get("trace", [])) + [label]


def _plain(value):
    if isinstance(value, Decimal):
        return float(value.quantize(Decimal("0.001")))
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


def score_fields(doc_type: str, fields: dict, llm_filled: list, totals_ok) -> float:
    weights = WEIGHTS.get(doc_type)
    if not weights:
        return 0.0
    score = sum(w * (0.8 if k in llm_filled else 1.0) for k, w in weights.items() if fields.get(k) is not None)
    if totals_ok is False:
        score *= 0.6
    return score


def _coerce(key: str, raw):
    if not isinstance(raw, (str, int, float)):
        return None
    if key in DATE_FIELDS:
        try:
            return date.fromisoformat(str(raw).strip())
        except ValueError:
            found = iter_dates(str(raw))
            return found[0][2] if found else None
    if key in AMOUNT_FIELDS:
        value = parse_amount(raw)
        return abs(value) if value is not None else None
    return str(raw).strip()[:150] or None


def _grounded(key: str, value, text: str) -> bool:
    """Anti-hallucination : la valeur proposée par le LLM doit exister dans le document."""
    if key in DATE_FIELDS:
        return value in {d for _, _, d in iter_dates(text)}
    if key in AMOUNT_FIELDS:
        return value in set(amounts_in(text))
    return norm(str(value)) in norm(text)


def merge_llm_fields(fields: dict, llm_out: dict, wanted: dict, text: str):
    filled, rejected = [], []
    for key in wanted:
        raw = llm_out.get(key)
        if raw in (None, "", "null") or fields.get(key) is not None:
            continue
        value = _coerce(key, raw)
        if value is None or not _grounded(key, value, text):
            rejected.append(key)
            continue
        fields[key] = value
        filled.append(key)
    return filled, rejected


# --------------------------------------------------------------------------- nœuds
def load_content(state: PipelineState):
    req, settings = state["request"], state["settings"]
    if req.file_kind in ("EXCEL", "CSV"):
        return {"rows": read_tabular_rows(req.path, req.file_kind), "trace": _t(state, "load:spreadsheet")}
    reader = read_pdf if req.file_kind == "PDF" else read_image
    content = reader(req.path, settings)
    warnings = list(state["warnings"]) + content.warnings
    if content.source != "pdf_text" and content.text_confidence < 0.6:
        warnings.append(f"Qualité OCR faible ({content.text_confidence:.0%}) : vérification recommandée.")
    return {"content": content, "warnings": warnings, "trace": _t(state, f"load:{content.source}")}


def classify(state: PipelineState):
    req, settings = state["request"], state["settings"]
    warnings = list(state["warnings"])

    if state.get("rows") is not None:
        if req.document_type == T.UNKNOWN.value:
            return {"doc_type": T.EXCEL_TRANSACTIONS.value, "classification": "file_kind",
                    "trace": _t(state, "classify:file_kind")}
        if req.document_type in TABULAR_TYPES:
            return {"doc_type": req.document_type, "classification": "user", "trace": _t(state, "classify:user")}
        raise ExtractionError(
            "Un fichier Excel/CSV ne peut être traité que comme « relevé bancaire » ou "
            "« transactions Excel » : corrige le type du document puis relance l'extraction.")

    if req.document_type != T.UNKNOWN.value:
        return {"doc_type": req.document_type, "classification": "user", "trace": _t(state, "classify:user")}

    content = state["content"]
    doc_type, _score = classify_text(content.lines)
    how = "rules"
    if doc_type == T.UNKNOWN.value and settings.ollama_enabled:
        try:
            guess = llm_client.classify_document(settings, content.text)
        except LlmError as exc:
            warnings.append(f"Classification LLM indisponible ({exc}).")
            guess = None
        if guess:
            doc_type, how = guess, "llm"
    if doc_type == INVOICE:
        doc_type, note = resolve_invoice_direction(content.lines, req.company_name, req.company_tax_id)
        if note:
            warnings.append(note)
    return {"doc_type": doc_type, "classification": how, "warnings": warnings,
            "trace": _t(state, f"classify:{how}")}


def parse(state: PipelineState):
    req, doc_type = state["request"], state["doc_type"]
    if state.get("rows") is not None:
        outcome = parse_transactions(state["rows"], req.currency)
    else:
        lines = state["content"].lines
        if doc_type in INVOICES:
            outcome = parse_invoice(lines, doc_type, req.currency, req.company_name)
        elif doc_type == T.PAYMENT_RECEIPT.value:
            outcome = parse_payment_receipt(lines, req.currency)
        elif doc_type == T.EXPENSE_RECEIPT.value:
            outcome = parse_expense_receipt(lines, req.currency, req.company_name)
        elif doc_type == T.BANK_STATEMENT.value:
            outcome = parse_statement_lines(lines, req.currency)
        else:
            outcome = ParseOutcome({})
    return {"fields": outcome.fields, "quality": outcome.quality,
            "warnings": list(state["warnings"]) + outcome.warnings, "trace": _t(state, "parse")}


def route_after_parse(state: PipelineState) -> str:
    settings, doc_type, fields = state["settings"], state["doc_type"], state["fields"]
    if not settings.ollama_enabled or state.get("rows") is not None or doc_type not in LLM_SCHEMA:
        return "finalize"
    if not any(fields.get(k) is None for k in LLM_SCHEMA[doc_type]):
        return "finalize"
    critical_missing = any(fields.get(k) is None for k in CRITICAL[doc_type])
    score = score_fields(doc_type, fields, [], check_totals(fields) if doc_type in INVOICES else None)
    return "llm_refine" if critical_missing or score < settings.llm_threshold else "finalize"


def llm_refine(state: PipelineState):
    settings, doc_type = state["settings"], state["doc_type"]
    fields, warnings = dict(state["fields"]), list(state["warnings"])
    wanted = {k: d for k, d in LLM_SCHEMA[doc_type].items() if fields.get(k) is None}
    text = state["content"].text
    try:
        llm_out = llm_client.extract_fields(settings, doc_type, text, wanted)
    except LlmError as exc:
        warnings.append(f"LLM local indisponible ({exc}) : extraction par règles uniquement.")
        return {"warnings": warnings, "llm_used": False, "trace": _t(state, "llm:unavailable")}

    filled, rejected = merge_llm_fields(fields, llm_out, wanted, text)
    if filled:
        warnings.append("Champs complétés par le LLM local (à vérifier) : " + ", ".join(filled) + ".")
    if rejected:
        warnings.append(
            "Valeurs proposées par le LLM rejetées (absentes du document) : " + ", ".join(rejected) + "."
        )
    return {"fields": fields, "warnings": warnings, "llm_filled": filled, "llm_used": True,
            "trace": _t(state, "llm:refine")}


def finalize(state: PipelineState):
    doc_type = state["doc_type"]
    fields, warnings = dict(state["fields"]), list(state["warnings"])
    llm_filled = state.get("llm_filled", [])
    content = state.get("content")  # None pour Excel / CSV

    if doc_type not in MODELS:
        warnings.append(
            "Type de document non reconnu : choisis-le manuellement puis relance l'extraction."
        )
        data, confidence = {"document_type": T.UNKNOWN.value}, 0.0
    else:
        totals_ok = check_totals(fields) if doc_type in INVOICES else None
        if totals_ok is False:
            warnings.append("Incohérence : HT + TVA (+ timbre) ne correspond pas au TTC.")
        missing = [k for k in CRITICAL.get(doc_type, ()) if fields.get(k) is None]
        if missing:
            warnings.append("Champs critiques non trouvés : " + ", ".join(missing) + ".")

        if doc_type in WEIGHTS:
            base = score_fields(doc_type, fields, llm_filled, totals_ok)
        else:  # relevés / transactions : qualité mesurée par le parseur
            base = state.get("quality") or 0.0
        text_conf = content.text_confidence if content else 1.0
        confidence = round(min(max(text_conf * base, 0.0), 1.0), 4)

        try:
            model = MODELS[doc_type].model_validate({"document_type": doc_type, **fields})
        except ValidationError as exc:
            raise ExtractionError("Les données extraites sont incohérentes avec le schéma.") from exc
        data = model.model_dump(mode="json")

    meta = {
        "schema_version": SCHEMA_VERSION,
        "classification": state.get("classification"),
        "source": content.source if content else "spreadsheet",
        "engine": content.engine if content else None,
        "pages": content.pages if content else None,
        "preprocessing": content.steps if content else [],
        "text_confidence": round(content.text_confidence, 4) if content else None,
        "llm_used": bool(state.get("llm_used")),
        "llm_filled_fields": llm_filled,
        "warnings": warnings,
        "trace": _t(state, "finalize"),
    }
    return {"result": ExtractionResult(doc_type, data, confidence, meta)}


# --------------------------------------------------------------------------- graphe
def build_graph():
    graph = StateGraph(PipelineState)
    graph.add_node("load_content", load_content)
    graph.add_node("classify", classify)
    graph.add_node("parse", parse)
    graph.add_node("llm_refine", llm_refine)
    graph.add_node("finalize", finalize)

    graph.add_edge(START, "load_content")
    graph.add_edge("load_content", "classify")
    graph.add_edge("classify", "parse")
    graph.add_conditional_edges(
        "parse", route_after_parse, {"llm_refine": "llm_refine", "finalize": "finalize"}
    )
    graph.add_edge("llm_refine", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


_graph = None


def run_extraction(request: ExtractionRequest, settings: ExtractionSettings) -> ExtractionResult:
    """Point d'entrée du pipeline : lève ExtractionError en cas d'échec."""
    global _graph
    if _graph is None:
        _graph = build_graph()
    state = _graph.invoke({
        "request": request, "settings": settings,
        "warnings": [], "llm_filled": [], "llm_used": False, "trace": [],
    })
    return state["result"]