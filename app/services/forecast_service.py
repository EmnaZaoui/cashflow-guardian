"""Position de trésorerie et prévision : assemble le solde, les factures ouvertes et les flux récurrents."""
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.models import Invoice, Party, Transaction
from app.models.finance import InvoiceDirection, InvoiceStatus
from app.models.treasury import FlowDirection, RecurringFlow
from app.services.balance_service import ZERO, d3, effective_clause, resolve_balance
from app.treasury.engine import (
    HORIZONS, FlowEvent, Thresholds, build_timeline, jsonable, summarize,
)
from app.treasury.recurrence import occurrences

BUCKETS = ("overdue", "0_7", "8_30", "31_60", "61_90", "over_90")


@dataclass(frozen=True)
class ForecastOptions:
    horizon_days: int = 30
    receivable_delay_days: int = 0   # retard moyen de paiement des clients
    payable_delay_days: int = 0      # délai supplémentaire obtenu des fournisseurs
    include_overdue_receivables: bool = False
    include_recurring: bool = True


@dataclass(frozen=True)
class OpenInvoice:
    id: object
    direction: str
    number: str
    number_key: str
    party_name: str
    party_key: str
    due_date: date
    remaining: Decimal
    currency: str


def open_invoices(company_id) -> list[OpenInvoice]:
    rows = db.session.execute(
        db.select(Invoice.id, Invoice.direction, Invoice.invoice_number, Invoice.number_key,
                  Invoice.due_date, Invoice.total_ttc, Invoice.paid_amount, Invoice.currency,
                  Party.name, Party.name_key)
        .join(Party, Party.id == Invoice.party_id)
        .where(Invoice.company_id == company_id, Invoice.status != InvoiceStatus.PAID.value)
    ).all()
    result = []
    for r in rows:
        remaining = d3(r.total_ttc) - d3(r.paid_amount)
        if remaining > 0:
            result.append(OpenInvoice(r.id, r.direction, r.invoice_number, r.number_key, r.name,
                                      r.name_key, r.due_date, remaining, r.currency))
    return result


def _bucket(days_until_due: int) -> str:
    if days_until_due < 0:
        return "overdue"
    for name, limit in (("0_7", 7), ("8_30", 30), ("31_60", 60), ("61_90", 90)):
        if days_until_due <= limit:
            return name
    return "over_90"


def _aging(invoices, direction: str, today: date) -> dict:
    items = [i for i in invoices if i.direction == direction]
    buckets = {name: ZERO for name in BUCKETS}
    for inv in items:
        buckets[_bucket((inv.due_date - today).days)] += inv.remaining
    return {
        "count": len(items),
        "total": sum((i.remaining for i in items), ZERO),
        "overdue_count": sum(1 for i in items if i.due_date < today),
        "overdue_total": buckets["overdue"],
        "buckets": buckets,
    }


# --------------------------------------------------------------------------- position (trésorerie réelle)
def position(company, today: date | None = None) -> dict:
    today = today or date.today()
    currency = company.settings.currency
    balance = resolve_balance(company.id, today, currency)
    all_invoices = open_invoices(company.id)
    invoices = [i for i in all_invoices if i.currency == currency]
    foreign = len(all_invoices) - len(invoices)

    effective, _ = effective_clause(company.id, today, currency)
    received, paid = db.session.execute(db.select(
        db.func.coalesce(db.func.sum(db.case((Transaction.amount > 0, Transaction.amount), else_=0)), 0),
        db.func.coalesce(db.func.sum(db.case((Transaction.amount < 0, -Transaction.amount), else_=0)), 0),
    ).where(effective, Transaction.tx_date >= today - timedelta(days=29))).one()
    received, paid = d3(received), d3(paid)

    receivables = _aging(invoices, InvoiceDirection.RECEIVABLE.value, today)
    payables = _aging(invoices, InvoiceDirection.PAYABLE.value, today)
    warnings = list(balance.warnings)
    if foreign:
        warnings.append({"code": "FOREIGN_CURRENCY_IGNORED",
                         "message": f"{foreign} facture(s) en devise étrangère ignorée(s) (aucune conversion)."})
    return jsonable({
        "as_of": today,
        "currency": currency,
        "balance": balance,
        "receivables": receivables,
        "payables": payables,
        "net_position": balance.amount + receivables["total"] - payables["total"],
        "last_30_days": {"received": received, "paid": paid, "net": received - paid},
        "warnings": warnings,
    })


# --------------------------------------------------------------------------- flux prévisionnels
def load_events(company_id, today: date, opts: ForecastOptions, currency: str):
    end = today + timedelta(days=opts.horizon_days)
    events, warnings = [], []
    excluded_total, excluded_count, foreign = ZERO, 0, 0

    for inv in open_invoices(company_id):
        if inv.currency != currency:
            foreign += 1
            continue
        label = f"{inv.party_name} — {inv.number}"
        if inv.direction == InvoiceDirection.RECEIVABLE.value:
            expected = inv.due_date + timedelta(days=opts.receivable_delay_days)
            overdue = expected < today
            if overdue:
                if not opts.include_overdue_receivables:
                    excluded_total += inv.remaining
                    excluded_count += 1
                    continue
                expected = today
            events.append(FlowEvent(expected, inv.remaining, "RECEIVABLE", label, str(inv.id), overdue))
        else:
            expected = inv.due_date + timedelta(days=opts.payable_delay_days)
            events.append(FlowEvent(max(expected, today), -inv.remaining, "PAYABLE", label,
                                    str(inv.id), expected < today))

    if opts.include_recurring:
        flows = db.session.scalars(db.select(RecurringFlow).where(
            RecurringFlow.company_id == company_id, RecurringFlow.is_active.is_(True)))
        for flow in flows:
            inflow = flow.direction == FlowDirection.INFLOW.value
            for day in occurrences(flow.frequency, flow.start_date, flow.end_date, today, end):
                events.append(FlowEvent(day, d3(flow.amount) if inflow else -d3(flow.amount),
                                        "RECURRING_IN" if inflow else "RECURRING_OUT",
                                        flow.label, str(flow.id)))

    if excluded_count:
        warnings.append({"code": "OVERDUE_RECEIVABLES_EXCLUDED", "message": (
            f"{excluded_count} créance(s) échue(s) ({excluded_total:,.3f} {currency}) exclue(s) du scénario "
            "par prudence. Utilise include_overdue_receivables=true pour les inclure.")})
    if foreign:
        warnings.append({"code": "FOREIGN_CURRENCY_IGNORED",
                         "message": f"{foreign} facture(s) en devise étrangère ignorée(s) (aucune conversion)."})
    info = {"warnings": warnings, "excluded": {
        "overdue_receivables": {"count": excluded_count, "total": excluded_total},
        "foreign_currency_invoices": foreign,
    }}
    return events, info


def _prepare(company, opts: ForecastOptions, today: date):
    currency = company.settings.currency
    thresholds = Thresholds(d3(company.settings.low_balance_threshold),
                            d3(company.settings.critical_balance_threshold))
    balance = resolve_balance(company.id, today, currency)
    events, info = load_events(company.id, today, opts, currency)
    timeline = build_timeline(balance.amount, today, opts.horizon_days, events)
    return currency, thresholds, balance, info, timeline


def forecast(company, opts: ForecastOptions, today: date | None = None) -> dict:
    today = today or date.today()
    currency, thresholds, balance, info, timeline = _prepare(company, opts, today)
    return jsonable({
        "as_of": today,
        "currency": currency,
        "horizon_days": opts.horizon_days,
        "balance": balance,
        "assumptions": opts,
        "summary": summarize(balance.amount, timeline, today, opts.horizon_days, thresholds),
        "timeline": timeline,
        "excluded": info["excluded"],
        "warnings": balance.warnings + info["warnings"],
    })


def horizons_summary(company, opts: ForecastOptions, today: date | None = None) -> dict:
    """Résumé pour 7, 30, 60 et 90 jours, avec un seul calcul sur 90 jours."""
    today = today or date.today()
    currency, thresholds, balance, info, timeline = _prepare(
        company, replace(opts, horizon_days=max(HORIZONS)), today)
    return jsonable({
        "as_of": today,
        "currency": currency,
        "balance": balance,
        "assumptions": opts,
        "horizons": {str(h): summarize(balance.amount, timeline, today, h, thresholds) for h in HORIZONS},
        "excluded": info["excluded"],
        "warnings": balance.warnings + info["warnings"],
    })