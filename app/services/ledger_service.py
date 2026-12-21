"""Lecture des tiers, factures et transactions (toujours filtrées par entreprise)."""
from datetime import date

from app.errors import ApiError
from app.extensions import db
from app.models import Invoice, Party, Transaction
from app.models.finance import InvoiceStatus
from app.utils.db import commit_or_conflict
from app.validation.keys import party_key


def _paginate(stmt, page, per_page):
    return db.paginate(stmt, page=page, per_page=per_page, max_per_page=100, error_out=False)


def list_parties(company_id, page, per_page, kind=None, search=None):
    stmt = db.select(Party).where(Party.company_id == company_id)
    if kind:
        stmt = stmt.where(Party.kind == kind)
    if search:
        stmt = stmt.where(Party.name.icontains(search, autoescape=True))
    return _paginate(stmt.order_by(Party.name), page, per_page)


def update_party(company_id, party_id, data: dict) -> Party:
    party = db.session.scalar(db.select(Party).where(Party.id == party_id, Party.company_id == company_id))
    if party is None:
        raise ApiError("Fiche introuvable.", 404, "not_found")
    for field, value in data.items():
        setattr(party, field, value)
    if "name" in data:
        party.name_key = party_key(data["name"])
    commit_or_conflict("Une fiche portant ce nom existe déjà.")
    return party


def list_invoices(company_id, page, per_page, direction=None, status=None, party_id=None,
                  due_before=None, due_after=None, overdue=False):
    stmt = db.select(Invoice).where(Invoice.company_id == company_id)
    if direction:
        stmt = stmt.where(Invoice.direction == direction)
    if status:
        stmt = stmt.where(Invoice.status == status)
    if party_id:
        stmt = stmt.where(Invoice.party_id == party_id)
    if due_before:
        stmt = stmt.where(Invoice.due_date <= due_before)
    if due_after:
        stmt = stmt.where(Invoice.due_date >= due_after)
    if overdue:
        stmt = stmt.where(Invoice.due_date < date.today(), Invoice.status != InvoiceStatus.PAID.value)
    return _paginate(stmt.order_by(Invoice.due_date, Invoice.created_at), page, per_page)


def list_transactions(company_id, page, per_page, source=None, date_from=None, date_to=None):
    stmt = db.select(Transaction).where(Transaction.company_id == company_id)
    if source:
        stmt = stmt.where(Transaction.source == source)
    if date_from:
        stmt = stmt.where(Transaction.tx_date >= date_from)
    if date_to:
        stmt = stmt.where(Transaction.tx_date <= date_to)
    return _paginate(stmt.order_by(Transaction.tx_date.desc(), Transaction.created_at.desc()), page, per_page)