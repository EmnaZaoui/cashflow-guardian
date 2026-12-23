"""Rapprochement : suggestions (lecture) et application (décision humaine)."""
from datetime import date, timedelta

from app.errors import ApiError
from app.extensions import db
from app.models import Document, Transaction
from app.models.finance import TransactionSource
from app.models.treasury import InvoicePayment, PaymentSource
from app.services import payment_service
from app.services.balance_service import d3
from app.services.forecast_service import open_invoices
from app.treasury.engine import jsonable
from app.treasury.matching import TxCandidate, suggest
from app.utils.db import commit_or_conflict
from app.validation.keys import invoice_number_key

LOOKBACK_DAYS = 365
MAX_TRANSACTIONS = 5000


def _candidates(company, today: date) -> list[TxCandidate]:
    cid, currency = company.id, company.settings.currency
    txs = db.session.scalars(
        db.select(Transaction)
        .where(Transaction.company_id == cid, Transaction.currency == currency,
               Transaction.tx_date <= today, Transaction.tx_date >= today - timedelta(days=LOOKBACK_DAYS))
        .order_by(Transaction.tx_date.desc()).limit(MAX_TRANSACTIONS)
    ).all()
    allocated = {tx_id: d3(total) for tx_id, total in db.session.execute(
        db.select(InvoicePayment.transaction_id, db.func.sum(InvoicePayment.amount))
        .where(InvoicePayment.company_id == cid, InvoicePayment.transaction_id.is_not(None))
        .group_by(InvoicePayment.transaction_id)).all()}

    receipt_docs = {t.document_id for t in txs if t.source == TransactionSource.PAYMENT_RECEIPT.value}
    related = {}
    if receipt_docs:
        for doc_id, data in db.session.execute(
                db.select(Document.id, Document.extracted_data).where(Document.id.in_(list(receipt_docs)))):
            key = invoice_number_key((data or {}).get("related_invoice"))
            if key:
                related[doc_id] = key

    result = []
    for t in txs:
        free = abs(d3(t.amount)) - allocated.get(t.id, d3(0))
        if free > 0:
            result.append(TxCandidate(t.id, t.tx_date, free, t.amount > 0, t.description or "",
                                      related.get(t.document_id), t.source))
    return result


def suggestions(company, today: date | None = None) -> list[dict]:
    today = today or date.today()
    invoices = [i for i in open_invoices(company.id) if i.currency == company.settings.currency]
    if not invoices:
        return []
    return jsonable(suggest(_candidates(company, today), invoices))


def apply_matches(actor, company_id, matches) -> list[tuple]:
    """Applique les rapprochements choisis. Tout ou rien : une erreur annule l'ensemble."""
    results = []
    for index, match in enumerate(matches, start=1):
        try:
            invoice = payment_service.get_invoice_or_404(company_id, match.invoice_id, lock=True)
            tx = payment_service.get_transaction_or_404(company_id, match.transaction_id)
            if match.amount is not None:
                amount = d3(match.amount)
            else:
                free = abs(d3(tx.amount)) - payment_service.allocated(tx.id)
                amount = min(free, d3(invoice.total_ttc) - d3(invoice.paid_amount))
            payment = payment_service.record_payment(
                actor, invoice, amount, tx.tx_date, tx, PaymentSource.RECONCILIATION.value)
            results.append((payment, invoice))
        except ApiError as exc:
            db.session.rollback()
            raise ApiError(f"Rapprochement n°{index} : {exc.message}", exc.status_code, exc.code)
    commit_or_conflict()
    return results