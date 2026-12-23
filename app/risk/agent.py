"""Risk Detection Agent : graphe LangGraph qui enquête sur les risques détectés et les explique.

select_focus -> investigate -> [narrate -> verify] -> finalize

Le niveau de risque est DÉJÀ calculé par le moteur de règles : l'agent ne le modifie jamais.
Le LLM (Ollama, local) ne fait que reformuler des faits. Tout chiffre qu'il écrit doit exister dans
ces faits, sinon son texte est rejeté et remplacé par un texte généré par règles.
"""
import json
import logging
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from app.extraction import llm_client
from app.extraction.errors import LlmError
from app.extraction.parsers import parse_amount
from app.extraction.settings import ExtractionSettings
from app.risk.types import HIGH, LOW, MEDIUM, RANK

log = logging.getLogger(__name__)

MAX_FOCUS = 5
MAX_FACTS_CHARS = 7000
ID_KEYS = {"id", "ref_id", "document_id", "assessment_id"}
SYSTEM_FR = (
    "Tu es un analyste de trésorerie pour une PME tunisienne. Tu reçois des faits calculés par un moteur "
    "de règles (JSON). Rédige en français, de façon factuelle et concise. "
    "RÈGLES : n'invente aucun chiffre, aucune date, aucun nom ; recopie les montants exactement comme "
    "fournis ; ne modifie jamais la gravité ; ne donne pas de conseil non demandé. "
    'Réponds UNIQUEMENT avec un objet JSON : {"summary": "...", "explanations": '
    '[{"fingerprint": "...", "text": "..."}]}. Une explication de 2 à 3 phrases par risque, en reprenant '
    "exactement le fingerprint fourni."
)


@dataclass(frozen=True)
class AgentTools:
    """Outils d'investigation (fournis par le service : requêtes en base, résultats JSON)."""

    receivables_by_customer: Callable[[], list]   # quels clients doivent encore payer ?
    overdue_invoices: Callable[[], list]          # quelles factures sont en retard ?


class AgentState(TypedDict, total=False):
    risks: list
    context: dict
    tools: AgentTools
    settings: ExtractionSettings
    focus: list
    facts: dict
    investigation: dict
    llm_used: bool
    llm_texts: dict
    llm_summary: str | None
    warnings: list
    result: dict
    trace: list


# --------------------------------------------------------------------------- vérification des chiffres
_NUM = re.compile(r"\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)?")


def _numbers(text: str) -> set:
    found = set()
    for token in _NUM.findall(text):
        value = parse_amount(token)
        if value is not None:
            found.add(value)
    return found


def allowed_numbers(facts) -> set:
    allowed = set()
    for value in _numbers(json.dumps(facts, ensure_ascii=False)):
        allowed.update({value, value.quantize(Decimal("1"), ROUND_HALF_UP),
                        value.quantize(Decimal("0.1"), ROUND_HALF_UP)})
    return allowed


def unsupported_numbers(text: str, allowed: set) -> list:
    """Chiffres du texte absents des faits (les petits entiers 0 à 10 sont tolérés : « 2 factures »)."""
    bad = []
    for value in _numbers(text):
        small = value == value.to_integral_value() and 0 <= value <= 10
        if not small and value not in allowed:
            bad.append(str(value))
    return bad


# --------------------------------------------------------------------------- helpers
def _t(state, label: str) -> list:
    return list(state.get("trace", [])) + [label]


def _strip_ids(value):
    if isinstance(value, dict):
        return {k: _strip_ids(v) for k, v in value.items() if k not in ID_KEYS}
    if isinstance(value, list):
        return [_strip_ids(v) for v in value]
    return value


def _safe(tool, label: str, warnings: list) -> list:
    try:
        result = tool()
        return result if isinstance(result, list) else []
    except Exception as exc:  # noqa: BLE001 : un outil en échec ne bloque pas l'enquête
        log.warning("Outil d'investigation « %s » en échec : %s", label, exc)
        warnings.append(f"Outil « {label} » indisponible : investigation partielle.")
        return []


def _facts(focus, context, receivables, overdue, evidence_n: int, list_n: int) -> dict:
    return {
        "context": context,
        "risks": [{
            "fingerprint": r["fingerprint"], "type": r["type"], "severity": r["severity"],
            "title": r["title"], "message": r["message"], "rule": r.get("rule"),
            "metrics": r.get("metrics") or {}, "evidence": (r.get("evidence") or [])[:evidence_n],
        } for r in focus],
        "receivables_by_customer": receivables[:list_n],
        "overdue_invoices": overdue[:list_n],
    }


def _template_text(risk: dict) -> str:
    return f"{risk['message']} Règle appliquée : {risk.get('rule') or 'n/a'}"


def _template_summary(risks: list) -> str:
    if not risks:
        return "Aucun risque détecté sur l'horizon de prévision."
    counts = {level: sum(1 for r in risks if r["severity"] == level) for level in (HIGH, MEDIUM, LOW)}
    top = max(risks, key=lambda r: RANK.get(r["severity"], 0))
    return (f"{len(risks)} risque(s) détecté(s) : {counts[HIGH]} élevé(s), {counts[MEDIUM]} moyen(s), "
            f"{counts[LOW]} faible(s). Priorité : {top['title']}.")


# --------------------------------------------------------------------------- nœuds
def select_focus(state: AgentState):
    ranked = sorted(state["risks"], key=lambda r: -RANK.get(r["severity"], 0))
    return {"focus": ranked[:MAX_FOCUS], "trace": _t(state, "select_focus")}


def investigate(state: AgentState):
    tools, focus, context = state["tools"], state["focus"], state["context"]
    warnings = list(state.get("warnings", []))
    receivables = _safe(tools.receivables_by_customer, "créances par client", warnings)
    overdue = _safe(tools.overdue_invoices, "factures échues", warnings)

    facts = _facts(focus, context, receivables, overdue, 4, 8)
    if len(json.dumps(facts, ensure_ascii=False)) > MAX_FACTS_CHARS:
        facts = _facts(focus, context, receivables, overdue, 2, 4)
    return {
        "facts": _strip_ids(facts),
        "investigation": {"receivables_by_customer": receivables[:10], "overdue_invoices": overdue[:20]},
        "warnings": warnings,
        "trace": _t(state, "investigate"),
    }


def route_after_investigation(state: AgentState) -> str:
    return "narrate" if state["settings"].ollama_enabled and state["focus"] else "finalize"


def narrate(state: AgentState):
    warnings = list(state.get("warnings", []))
    user = ("Faits de l'analyse (JSON). Rédige le résumé et une explication par risque.\n"
            + json.dumps(state["facts"], ensure_ascii=False))
    try:
        out = llm_client.chat_json(state["settings"], SYSTEM_FR, user)
    except LlmError as exc:
        warnings.append(f"LLM local indisponible ({exc}) : explications générées par règles.")
        return {"warnings": warnings, "llm_used": False, "llm_texts": {}, "llm_summary": None,
                "trace": _t(state, "narrate:unavailable")}
    return {"warnings": warnings, "llm_used": True, "llm_texts": {"_raw": out}, "trace": _t(state, "narrate")}


def verify(state: AgentState):
    warnings = list(state.get("warnings", []))
    raw = (state.get("llm_texts") or {}).get("_raw") or {}
    allowed = allowed_numbers(state["facts"])
    focus_fps = {r["fingerprint"] for r in state["focus"]}

    texts: dict[str, str] = {}
    for item in raw.get("explanations") or []:
        if not isinstance(item, dict):
            continue
        fingerprint, text = item.get("fingerprint"), item.get("text")
        if fingerprint not in focus_fps or not isinstance(text, str) or not text.strip():
            continue
        bad = unsupported_numbers(text, allowed)
        if bad:
            warnings.append(f"Explication du LLM rejetée pour {fingerprint} (chiffres absents des faits : "
                            f"{', '.join(bad[:3])}).")
            continue
        texts[fingerprint] = text.strip()[:1200]

    summary = raw.get("summary")
    kept_summary = None
    if isinstance(summary, str) and summary.strip():
        if unsupported_numbers(summary, allowed):
            warnings.append("Résumé du LLM rejeté (chiffres absents des faits).")
        else:
            kept_summary = summary.strip()[:600]
    return {"llm_texts": texts, "llm_summary": kept_summary, "warnings": warnings,
            "trace": _t(state, "verify")}


def finalize(state: AgentState):
    llm_texts = state.get("llm_texts") or {}
    explanations = []
    for risk in state["focus"]:
        text = llm_texts.get(risk["fingerprint"])
        explanations.append({
            "fingerprint": risk["fingerprint"], "severity": risk["severity"], "title": risk["title"],
            "text": text or _template_text(risk), "source": "llm" if text else "rules",
        })
    return {"result": {
        "summary": state.get("llm_summary") or _template_summary(state["risks"]),
        "explanations": explanations,
        "investigation": state.get("investigation", {}),
        "llm_used": bool(state.get("llm_used")),
        "warnings": state.get("warnings", []),
        "trace": _t(state, "finalize"),
    }}


# --------------------------------------------------------------------------- graphe
def build_graph():
    graph = StateGraph(AgentState)
    graph.add_node("select_focus", select_focus)
    graph.add_node("investigate", investigate)
    graph.add_node("narrate", narrate)
    graph.add_node("verify", verify)
    graph.add_node("finalize", finalize)

    graph.add_edge(START, "select_focus")
    graph.add_edge("select_focus", "investigate")
    graph.add_conditional_edges(
        "investigate", route_after_investigation, {"narrate": "narrate", "finalize": "finalize"}
    )
    graph.add_edge("narrate", "verify")
    graph.add_edge("verify", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


_graph = None


def run_agent(risks: list, context: dict, tools: AgentTools, settings: ExtractionSettings) -> dict:
    """Point d'entrée : `risks` = risques du moteur (dicts JSON), `context` = solde, devise, horizon..."""
    global _graph
    if _graph is None:
        _graph = build_graph()
    state = _graph.invoke({
        "risks": risks, "context": context, "tools": tools, "settings": settings,
        "warnings": [], "llm_used": False, "llm_texts": {}, "trace": [],
    })
    return state["result"]