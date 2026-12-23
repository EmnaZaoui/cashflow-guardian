"""Contrôle qualité, correction manuelle, validation, doublons et réouverture des documents."""
import difflib
import uuid
from datetime import date
from decimal import Decimal

from flask import current_app
from sqlalchemy.exc import IntegrityError

from app.errors import ApiError
from app.extensions import db
from app.extraction.schemas import (
    ExpenseReceiptData, InvoiceData, PaymentReceiptData, TransactionsData,
)

from app.models.base import utcnow
from app.models.document import DocumentStatus as S
from app.models.document import DocumentType as T
from app.models.finance import InvoiceDirection, InvoiceStatus, PartyKind
from app.services import posting_service
from app.utils.db import commit_or_conflict
from app.utils.validation import validate_payload
from app.validation.issues import Report
from app.validation.keys import invoice_number_key, party_key
from app.validation.rules import INVOICES, TABULAR, Context, RuleSettings, dec, run_checks, to_date
from app.models import Company, Document, DocumentEvent, Invoice, Party, Role, Transaction
from app.models.treasury import InvoicePayment


MODELS = {
    T.SUPPLIER_INVOICE.value: InvoiceData, T.CUSTOMER_INVOICE.value: InvoiceData,
    T.PAYMENT_RECEIPT.value: PaymentReceiptData, T.EXPENSE_RECEIPT.value: ExpenseReceiptData,
    T.BANK_STATEMENT.value: TransactionsData, T.EXCEL_TRANSACTIONS.value: TransactionsData,
}
FAMILY = {
    T.SUPPLIER_INVOICE.value: "invoice", T.CUSTOMER_INVOICE.value: "invoice",
    T.PAYMENT_RECEIPT.value: "receipt", T.EXPENSE_RECEIPT.value: "expense",
    T.BANK_STATEMENT.value: "tabular", T.EXCEL_TRANSACTIONS.value: "tabular",
}


def _event(doc, user_id, from_status, to_status, comment=None) -> None:
    doc.events.append(DocumentEvent(
        user_id=user_id, from_status=from_status, to_status=to_status,
        comment=(comment or None) and comment[:500],
    ))


def _bad_status(doc) -> ApiError:
    return ApiError(f"Action impossible depuis le statut {doc.status}.", 409, "invalid_status_transition")


# --------------------------------------------------------------------------- contexte (requêtes)
def _rule_settings(company) -> RuleSettings:
    cfg = current_app.config
    return RuleSettings(
        currency=company.settings.currency if company.settings else "TND",
        max_amount=Decimal(str(cfg.get("VALIDATION_MAX_AMOUNT", 1_000_000))),
        anomaly_factor=Decimal(str(cfg.get("VALIDATION_ANOMALY_FACTOR", 5))),
        min_confidence=float(cfg.get("VALIDATION_MIN_CONFIDENCE", 0.6)),
        max_due_days=int(cfg.get("VALIDATION_MAX_DUE_DAYS", 365)),
        max_age_days=int(cfg.get("VALIDATION_MAX_AGE_DAYS", 730)),
        future_days=int(cfg.get("VALIDATION_FUTURE_DAYS", 7)),
    )


def _fill_invoice_context(ctx: Context, doc: Document, data: dict) -> None:
    cid = doc.company_id
    supplier = doc.document_type == T.SUPPLIER_INVOICE.value
    kind = (PartyKind.SUPPLIER if supplier else PartyKind.CUSTOMER).value
    direction = (InvoiceDirection.PAYABLE if supplier else InvoiceDirection.RECEIVABLE).value
    key = party_key(data.get("supplier" if supplier else "customer"))

    parties = db.session.execute(
        db.select(Party.id, Party.name, Party.name_key).where(Party.company_id == cid, Party.kind == kind)
    ).all()
    party_id = next((p.id for p in parties if p.name_key == key), None) if key else None
    ctx.party_exists = party_id is not None
    if key and not ctx.party_exists:
        scored = sorted(
            ((difflib.SequenceMatcher(None, key, p.name_key).ratio(), p.name) for p in parties),
            reverse=True,
        )
        ctx.similar_parties = [name for ratio, name in scored[:3] if ratio >= 0.85]

    number_key = invoice_number_key(data.get("invoice_number"))
    if number_key:
        base = db.select(Invoice).where(
            Invoice.company_id == cid, Invoice.direction == direction,
            Invoice.number_key == number_key, Invoice.document_id != doc.id,
        )
        same = db.session.scalars(base.where(Invoice.party_id == party_id).limit(1)).first() if party_id else None
        if same:
            ctx.duplicate_invoice = {"document_id": str(same.document_id), "invoice_number": same.invoice_number}
        other_stmt = base.where(Invoice.party_id != party_id) if party_id else base
        other = db.session.scalars(other_stmt.limit(1)).first()
        if other:
            ctx.same_number_other_party = {"document_id": str(other.document_id), "party": other.party.name}

    if party_id:
        ttc, inv_date = dec(data.get("total_ttc")), to_date(data.get("invoice_date"))
        if ttc is not None and inv_date:
            similar = db.session.scalars(db.select(Invoice).where(
                Invoice.company_id == cid, Invoice.direction == direction, Invoice.party_id == party_id,
                Invoice.invoice_date == inv_date, Invoice.total_ttc == ttc,
                Invoice.number_key != number_key, Invoice.document_id != doc.id,
            ).limit(1)).first()
            if similar:
                ctx.similar_invoice = {"document_id": str(similar.document_id),
                                       "invoice_number": similar.invoice_number}
        count, avg = db.session.execute(
            db.select(db.func.count(Invoice.id), db.func.avg(Invoice.total_ttc)).where(
                Invoice.company_id == cid, Invoice.party_id == party_id, Invoice.document_id != doc.id)
        ).one()
        ctx.party_invoice_count = count
        ctx.party_avg_ttc = Decimal(str(avg)) if avg is not None else None


def _build_context(doc: Document, data: dict) -> Context:
    company = db.session.get(Company, doc.company_id)
    ctx = Context(
        today=date.today(),
        settings=_rule_settings(company),
        extraction_confidence=(
            float(doc.extraction_confidence) if doc.extraction_confidence is not None else None
        ),
    )
    doc_type, cid = doc.document_type, doc.company_id
    if doc_type in INVOICES:
        _fill_invoice_context(ctx, doc, data)
    elif doc_type == T.PAYMENT_RECEIPT.value and data.get("related_invoice"):
        found = db.session.scalars(db.select(Invoice.id).where(
            Invoice.company_id == cid,
            Invoice.number_key == invoice_number_key(data["related_invoice"])).limit(1)).first()
        ctx.related_invoice_found = found is not None
    if doc_type in TABULAR or doc_type in (T.PAYMENT_RECEIPT.value, T.EXPENSE_RECEIPT.value):
        rows = posting_service.prepare_transactions(cid, doc_type, data)
        existing = posting_service.existing_fingerprints(cid, [r["fingerprint"] for r in rows], doc.id)
        ctx.already_imported = sum(1 for r in rows if r["fingerprint"] in existing)
    return ctx


# --------------------------------------------------------------------------- rapport
def get_report(doc: Document) -> Report:
    if not doc.extracted_data:
        raise ApiError("Aucune donnée extraite pour ce document.", 409, "no_extracted_data")
    data = doc.extracted_data
    return run_checks(doc.document_type, data, _build_context(doc, data))


# --------------------------------------------------------------------------- correction manuelle
def _recompute_summary(data: dict) -> None:
    txs = sorted(data["transactions"], key=lambda t: t["date"])
    amounts = [Decimal(str(t["amount"])) for t in txs]
    data["transactions"] = txs
    data["transaction_count"] = len(txs)
    data["total_in"] = float(sum((a for a in amounts if a > 0), Decimal(0)))
    data["total_out"] = float(sum((-a for a in amounts if a < 0), Decimal(0)))
    data["period_start"] = txs[0]["date"] if txs else None
    data["period_end"] = txs[-1]["date"] if txs else None


def correct_data(actor, doc: Document, payload) -> Document:
    if doc.status != S.PENDING_REVIEW.value:
        raise _bad_status(doc)
    old = dict(doc.extracted_data or {})
    meta = dict(old.pop("_meta", None) or {})

    new_type = payload.document_type or doc.document_type
    model = MODELS.get(new_type)
    if model is None:
        raise ApiError("Choisis d'abord un type de document valide.", 422, "invalid_document_type")
    current_family = FAMILY.get(doc.document_type)
    if new_type != doc.document_type and current_family and FAMILY[new_type] != current_family:
        raise ApiError("Changement de type impossible (famille de document différente) : "
                       "relance l'extraction.", 422, "type_family_mismatch")

    base = {k: v for k, v in old.items() if k in model.model_fields}
    merged = {**base, **payload.fields, "document_type": new_type}
    validated = validate_payload(model, merged).model_dump(mode="json")
    if FAMILY[new_type] == "tabular":
        _recompute_summary(validated)

    changes = {}
    for key in payload.fields:
        if key == "document_type":
            continue
        if key == "transactions":
            if validated["transactions"] != old.get("transactions"):
                before = len(old.get("transactions") or [])
                changes[key] = {"lines": f"{before} → {len(validated['transactions'])}"}
        elif validated.get(key) != old.get(key):
            changes[key] = {"from": old.get(key), "to": validated.get(key)}
    type_changed = new_type != doc.document_type
    if not changes and not payload.document_type:
        raise ApiError("Aucune modification détectée.", 422, "no_change")

    if changes:
        meta["manually_corrected"] = True
        meta["corrected_fields"] = sorted(set(meta.get("corrected_fields", [])) | set(changes))
        entry = {"at": utcnow().isoformat(), "by": str(actor.id), "changes": changes}
        meta["corrections"] = (meta.get("corrections", []) + [entry])[-20:]
    if payload.document_type:
        meta["document_type_confirmed"] = True

    parts = []
    if changes:
        parts.append("Données corrigées : " + ", ".join(sorted(changes)))
    if type_changed:
        parts.append(f"type {doc.document_type} → {new_type}")
    elif payload.document_type:
        parts.append(f"type confirmé : {new_type}")
    doc.document_type = new_type
    doc.extracted_data = {**validated, "_meta": meta}
    _event(doc, actor.id, doc.status, doc.status, " ; ".join(parts))
    commit_or_conflict()
    return doc


# --------------------------------------------------------------------------- validation
def validate_document(actor, doc: Document, confirm_warnings: bool):
    if doc.status != S.PENDING_REVIEW.value:
        raise _bad_status(doc)
    report = get_report(doc)
    if report.errors:
        raise ApiError("Validation impossible : des erreurs bloquantes doivent être corrigées.",
                       422, "validation_failed", [i.to_dict() for i in report.errors])
    if report.warnings and not confirm_warnings:
        raise ApiError("Des avertissements doivent être confirmés explicitement (confirm_warnings=true).",
                       409, "warnings_require_confirmation", [i.to_dict() for i in report.warnings])

    data = doc.extracted_data
    try:
        summary = posting_service.post_document(doc, data)
        meta = dict(data.get("_meta") or {})
        meta["validation"] = {
            "validated_at": utcnow().isoformat(), "validated_by": str(actor.id),
            "acknowledged_warnings": [i.code for i in report.warnings], **summary,
        }
        doc.extracted_data = {**data, "_meta": meta}
        previous = doc.status
        doc.status = S.VALIDATED.value
        doc.reviewed_by_id, doc.reviewed_at, doc.status_reason = actor.id, utcnow(), None
        _event(doc, actor.id, previous, S.VALIDATED.value,
               f"Validé ({len(report.warnings)} avertissement(s) confirmé(s)).")
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ApiError("Conflit lors de l'enregistrement (validation simultanée ?). Réessaie.",
                       409, "conflict")
    return doc, report


# --------------------------------------------------------------------------- doublon métier
def mark_duplicate(actor, doc: Document, duplicate_of_id, reason: str | None) -> Document:
    if doc.status != S.PENDING_REVIEW.value:
        raise _bad_status(doc)
    if duplicate_of_id is None:
        found = next((i for i in get_report(doc).issues if i.code == "DUPLICATE_INVOICE"), None)
        if not found:
            raise ApiError("Aucun doublon détecté automatiquement : précise duplicate_of_id.",
                           422, "duplicate_of_required")
        duplicate_of_id = uuid.UUID(found.meta["document_id"])
    original = db.session.scalar(db.select(Document).where(
        Document.id == duplicate_of_id, Document.company_id == doc.company_id))
    if original is None:
        raise ApiError("Document d'origine introuvable.", 404, "not_found")
    if original.id == doc.id or original.status not in (S.PENDING_REVIEW.value, S.VALIDATED.value):
        raise ApiError("Le document d'origine doit être en attente de revue ou validé.", 422, "invalid_original")

    previous = doc.status
    doc.status = S.DUPLICATE.value
    doc.duplicate_of_id = original.id
    doc.status_reason = reason or f"Doublon du document « {original.original_filename} »."
    doc.reviewed_by_id, doc.reviewed_at = actor.id, utcnow()
    _event(doc, actor.id, previous, S.DUPLICATE.value, doc.status_reason)
    commit_or_conflict()
    return doc


# --------------------------------------------------------------------------- réouverture
def reopen(actor, doc: Document, reason: str) -> Document:
    if doc.status == S.VALIDATED.value:
        if actor.role != Role.ADMIN.value:
            raise ApiError("Seul un administrateur peut rouvrir un document validé.", 403, "forbidden")
        used = db.session.scalar(db.select(db.func.count(Invoice.id)).where(
            Invoice.document_id == doc.id,
            db.or_(Invoice.paid_amount > 0, Invoice.status != InvoiceStatus.OPEN.value)))
        if used:
            raise ApiError("Réouverture impossible : la facture a déjà des règlements enregistrés.",
                           409, "invoice_has_payments")
        reconciled = db.session.scalar(db.select(db.func.count(InvoicePayment.id)).where(
            InvoicePayment.transaction_id.in_(
                db.select(Transaction.id).where(Transaction.document_id == doc.id))))
        if reconciled:
            raise ApiError("Réouverture impossible : des transactions de ce document sont rapprochées "
                           "de factures. Annule d'abord ces règlements.", 409, "transactions_reconciled")
        posting_service.remove_derived(doc.id)
        if doc.extracted_data:
            data = dict(doc.extracted_data)
            meta = dict(data.get("_meta") or {})
            meta.pop("validation", None)
            doc.extracted_data = {**data, "_meta": meta}
    elif doc.status == S.DUPLICATE.value and doc.storage_path:
        doc.duplicate_of_id = None  # un doublon exact (sans fichier propre) ne peut pas être rouvert
    else:
        raise _bad_status(doc)

    previous = doc.status
    doc.status, doc.status_reason = S.PENDING_REVIEW.value, None
    doc.reviewed_by_id, doc.reviewed_at = None, None
    _event(doc, actor.id, previous, S.PENDING_REVIEW.value, f"Rouvert : {reason}")
    commit_or_conflict()
    return doc