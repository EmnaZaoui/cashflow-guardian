"""Trésorerie réelle : solde de référence (saisi ou issu d'un relevé) + mouvements postérieurs."""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from app.errors import ApiError
from app.extensions import db
from app.models import Transaction
from app.models.finance import TransactionSource as Src
from app.models.treasury import BalanceSnapshot
from app.utils.db import commit_or_conflict

ZERO = Decimal(0)
CENT = Decimal("0.001")
STALE_DAYS = 7


def d3(value) -> Decimal:
    return Decimal(str(value if value is not None else 0)).quantize(CENT)


@dataclass
class BalanceInfo:
    as_of: date
    amount: Decimal
    known: bool
    source: str  # MANUAL | BANK_STATEMENT | NONE
    anchor_date: date | None = None
    anchor_amount: Decimal | None = None
    movements_since_anchor: Decimal = ZERO
    last_bank_statement_date: date | None = None
    warnings: list = field(default_factory=list)


def last_bank_date(company_id, today: date, currency: str):
    return db.session.scalar(db.select(db.func.max(Transaction.tx_date)).where(
        Transaction.company_id == company_id, Transaction.source == Src.BANK_STATEMENT.value,
        Transaction.currency == currency, Transaction.tx_date <= today))


def effective_clause(company_id, today: date, currency: str):
    """Mouvements « réels » sans double comptage.

    Le relevé bancaire fait foi jusqu'à sa dernière date. Au-delà, les autres sources
    (reçus, dépenses, Excel) comblent le trou. Sans relevé, toutes les sources comptent."""
    bank = last_bank_date(company_id, today, currency)
    clause = db.and_(Transaction.company_id == company_id, Transaction.currency == currency,
                     Transaction.tx_date <= today)
    if bank is not None:
        clause = db.and_(clause, db.or_(Transaction.source == Src.BANK_STATEMENT.value,
                                        Transaction.tx_date > bank))
    return clause, bank


def resolve_balance(company_id, today: date, currency: str) -> BalanceInfo:
    snapshot = db.session.scalars(
        db.select(BalanceSnapshot)
        .where(BalanceSnapshot.company_id == company_id, BalanceSnapshot.as_of <= today)
        .order_by(BalanceSnapshot.as_of.desc(), BalanceSnapshot.created_at.desc()).limit(1)
    ).first()
    anchor = db.session.scalars(
        db.select(Transaction)
        .where(Transaction.company_id == company_id, Transaction.source == Src.BANK_STATEMENT.value,
               Transaction.currency == currency, Transaction.balance.is_not(None),
               Transaction.tx_date <= today)
        .order_by(Transaction.tx_date.desc(), Transaction.created_at.desc(), Transaction.line_no.desc())
        .limit(1)
    ).first()
    effective, bank_date = effective_clause(company_id, today, currency)

    if snapshot is not None and (anchor is None or snapshot.as_of >= anchor.tx_date):
        source, anchor_date, anchor_amount = "MANUAL", snapshot.as_of, d3(snapshot.amount)
        after = Transaction.tx_date > snapshot.as_of
    elif anchor is not None:
        source, anchor_date, anchor_amount = "BANK_STATEMENT", anchor.tx_date, d3(anchor.balance)
        after = db.or_(
            Transaction.tx_date > anchor.tx_date,
            db.and_(Transaction.tx_date == anchor.tx_date, db.or_(
                Transaction.created_at > anchor.created_at,
                db.and_(Transaction.created_at == anchor.created_at, Transaction.line_no > anchor.line_no))),
        )
    else:
        return BalanceInfo(today, ZERO, False, "NONE", last_bank_statement_date=bank_date, warnings=[{
            "code": "NO_BALANCE",
            "message": "Aucun solde connu : enregistre ton solde actuel (POST /treasury/balance) ou "
                       "valide un relevé bancaire comportant les soldes. Le calcul part de 0.",
        }])

    movements = d3(db.session.scalar(
        db.select(db.func.coalesce(db.func.sum(Transaction.amount), 0)).where(effective, after)))
    warnings = []
    stale = (today - anchor_date).days
    if stale > STALE_DAYS:
        warnings.append({"code": "STALE_BALANCE", "message": (
            f"Le dernier solde connu date de {stale} jours ({anchor_date:%d/%m/%Y}) : "
            "importe un relevé récent ou saisis le solde actuel.")})
    return BalanceInfo(today, anchor_amount + movements, True, source, anchor_date, anchor_amount,
                       movements, bank_date, warnings)


# --------------------------------------------------------------------------- soldes saisis
def create_snapshot(actor, company_id, amount, as_of, note) -> BalanceSnapshot:
    today = date.today()
    as_of = as_of or today
    if as_of > today:
        raise ApiError("La date du solde ne peut pas être dans le futur.", 422, "invalid_date")
    snapshot = BalanceSnapshot(company_id=company_id, as_of=as_of, amount=d3(amount), note=note,
                               created_by_id=actor.id)
    db.session.add(snapshot)
    commit_or_conflict()
    return snapshot


def list_snapshots(company_id, limit: int = 50) -> list[BalanceSnapshot]:
    return list(db.session.scalars(
        db.select(BalanceSnapshot).where(BalanceSnapshot.company_id == company_id)
        .order_by(BalanceSnapshot.as_of.desc(), BalanceSnapshot.created_at.desc()).limit(limit)))


def delete_snapshot(company_id, snapshot_id) -> None:
    snapshot = db.session.scalar(db.select(BalanceSnapshot).where(
        BalanceSnapshot.id == snapshot_id, BalanceSnapshot.company_id == company_id))
    if snapshot is None:
        raise ApiError("Solde introuvable.", 404, "not_found")
    db.session.delete(snapshot)
    commit_or_conflict()