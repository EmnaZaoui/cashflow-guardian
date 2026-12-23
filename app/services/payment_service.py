"""Règlements de factures (saisie manuelle ou issus d'un rapprochement)."""
from datetime import date
from decimal import Decimal

from app.errors import ApiError
from app.extensions import db
from app.models import Invoice, Transaction
from app.models.finance import InvoiceDirection, InvoiceStatus
from app.models.treasury import InvoicePayment, PaymentSource
from app.services.balance_service import d3
from app.utils.db import commit_or_conflict


def get_invoice_or_404(company_id, invoice_id, lock: bool = False) -> Invoice:
    stmt = db.select(Invoice).where(Invoice.id == invoice_id, Invoice.company_id == company_id)
    if lock:
        stmt = stmt.with_for_update()
    invoice = db.session.scalar(stmt)
    if invoice is None:
        raise ApiError("Facture introuvable.", 404, "not_found")
    return invoice


def get_transaction_or_404(company_id, tx_id) -> Transaction:
    tx = db.session.scalar(db.select(Transaction).where(
        Transaction.id == tx_id, Transaction.company_id == company_id))
    if tx is None:
        raise ApiError("Transaction introuvable.", 404, "not_found")
    return tx


def allocated(tx_id) -> Decimal:
    """Part d'une transaction déjà affectée à des factures."""
    return d3(db.session.scalar(db.select(db.func.coalesce(db.func.sum(InvoicePayment.amount), 0))
                                .where(InvoicePayment.transaction_id == tx_id)))


def _refresh_status(invoice: Invoice) -> None:
    paid, total = d3(invoice.paid_amount), d3(invoice.total_ttc)
    invoice.status = (InvoiceStatus.PAID if paid >= total
                      else InvoiceStatus.PARTIALLY_PAID if paid > 0 else InvoiceStatus.OPEN).value


def record_payment(actor, invoice: Invoice, amount, paid_on: date, tx: Transaction | None = None,
                   source: str = PaymentSource.MANUAL.value, note: str | None = None) -> InvoicePayment:
    """Ajoute un règlement (sans commit : l'appelant gère la transaction)."""
    amount = d3(amount)
    remaining = d3(invoice.total_ttc) - d3(invoice.paid_amount)
    if invoice.status == InvoiceStatus.PAID.value or remaining <= 0:
        raise ApiError("Cette facture est déjà soldée.", 409, "invoice_paid")
    if amount <= 0:
        raise ApiError("Le montant à affecter doit être positif.", 422, "invalid_amount")
    if amount > remaining:
        raise ApiError(f"Le montant dépasse le reste à payer ({remaining:,.3f}).", 422,
                       "amount_exceeds_remaining")

    if tx is not None:
        wants_inflow = invoice.direction == InvoiceDirection.RECEIVABLE.value
        if (tx.amount > 0) != wants_inflow:
            raise ApiError("Le sens de la transaction ne correspond pas à la facture "
                           "(encaissement pour une créance, décaissement pour une dette).",
                           422, "direction_mismatch")
        if tx.currency != invoice.currency:
            raise ApiError("La devise de la transaction diffère de celle de la facture.",
                           422, "currency_mismatch")
        free = abs(d3(tx.amount)) - allocated(tx.id)
        if amount > free:
            raise ApiError(f"Le montant dépasse la part non affectée de la transaction ({free:,.3f}).",
                           422, "amount_exceeds_transaction")
        paid_on = tx.tx_date

    payment = InvoicePayment(
        company_id=invoice.company_id, invoice_id=invoice.id,
        transaction_id=tx.id if tx else None, amount=amount, paid_on=paid_on,
        source=source, note=note, created_by_id=actor.id,
    )
    db.session.add(payment)
    invoice.paid_amount = d3(invoice.paid_amount) + amount
    _refresh_status(invoice)
    return payment


def add_payment(actor, invoice: Invoice, data) -> InvoicePayment:
    today = date.today()
    tx = get_transaction_or_404(invoice.company_id, data.transaction_id) if data.transaction_id else None
    paid_on = data.paid_on or today
    if paid_on > today:
        raise ApiError("La date de règlement ne peut pas être dans le futur.", 422, "invalid_date")
    payment = record_payment(actor, invoice, data.amount, paid_on, tx, PaymentSource.MANUAL.value, data.note)
    commit_or_conflict()
    return payment


def cancel_payment(invoice: Invoice, payment_id) -> None:
    payment = db.session.scalar(db.select(InvoicePayment).where(
        InvoicePayment.id == payment_id, InvoicePayment.invoice_id == invoice.id,
        InvoicePayment.company_id == invoice.company_id))
    if payment is None:
        raise ApiError("Règlement introuvable.", 404, "not_found")
    db.session.delete(payment)
    db.session.flush()
    total = db.session.scalar(db.select(db.func.coalesce(db.func.sum(InvoicePayment.amount), 0))
                              .where(InvoicePayment.invoice_id == invoice.id))
    invoice.paid_amount = d3(total)
    _refresh_status(invoice)
    commit_or_conflict()