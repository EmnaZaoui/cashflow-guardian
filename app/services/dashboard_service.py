"""Tableau de bord : agrège les modules 1 à 7 en une seule réponse, avec filtres."""
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from app.errors import ApiError
from app.extensions import db
from app.models import Document, Invoice, Party, Recommendation, Simulation, Transaction
from app.models.finance import InvoiceDirection, InvoiceStatus, PartyKind
from app.models.recommendation import RecommendationStatus
from app.reporting import series
from app.services import forecast_service, recommendation_service, risk_service
from app.services.balance_service import ZERO, d3, effective_clause
from app.services.forecast_service import ForecastOptions, OpenInvoice
from app.treasury.engine import HORIZONS, jsonable

MAX_ROWS = 50000
MAX_PERIOD_DAYS = 731
LIST_LIMIT = 10
TOP = 5


@dataclass(frozen=True)
class DashboardFilters:
    date_from: date | None = None
    date_to: date | None = None
    supplier_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    category: str | None = None
    horizon: int | None = None


def _dedupe(items) -> list:
    seen, out = set(), []
    for item in items:
        key = (item.get("code"), item.get("message"))
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _party(company_id, party_id, kind, label):
    if party_id is None:
        return None
    party = db.session.scalar(db.select(Party).where(
        Party.id == party_id, Party.company_id == company_id, Party.kind == kind))
    if party is None:
        raise ApiError(f"{label} introuvable.", 404, "not_found")
    return party


# --------------------------------------------------------------------------- entrées et sorties
def _rows(company_id, today, currency, start, end, category):
    clause, _ = effective_clause(company_id, today, currency)  
    stmt = db.select(Transaction.tx_date, Transaction.amount, Transaction.category).where(
        clause, Transaction.tx_date >= start, Transaction.tx_date <= end)
    if category:
        stmt = stmt.where(Transaction.category.is_(None) if category == series.UNCATEGORIZED
                          else db.func.lower(Transaction.category) == category.lower())
    found = db.session.execute(stmt.limit(MAX_ROWS + 1)).all()
    return [(r.tx_date, d3(r.amount), r.category) for r in found[:MAX_ROWS]], len(found) > MAX_ROWS


def _flows(company, today, start, end, category, warnings) -> dict:
    currency = company.settings.currency
    rows, truncated = _rows(company.id, today, currency, start, end, category)
    span = (end - start).days + 1
    prev_end = start - timedelta(days=1)
    prev_rows, _ = _rows(company.id, today, currency, prev_end - timedelta(days=span - 1), prev_end, category)
    current, previous = series.totals(rows), series.totals(prev_rows)
    if truncated:
        warnings.append({"code": "FLOWS_TRUNCATED",
                         "message": f"Plus de {MAX_ROWS} mouvements : les totaux sont partiels. Réduis la période."})
    gran = series.granularity(start, end)
    return {
        "granularity": gran, "totals": current, "previous": previous,
        "change_pct": {"inflow": series.change_pct(current["inflow"], previous["inflow"]),
                       "outflow": series.change_pct(current["outflow"], previous["outflow"])},
        "series": series.flow_series(rows, start, end, gran),
        "by_category": series.category_breakdown(rows),
    }


# --------------------------------------------------------------------------- factures
def _item(inv, party_id, today) -> dict:
    late = (today - inv.due_date).days
    item = {"id": inv.id, "number": inv.number, "party": {"id": party_id, "name": inv.party_name},
            "due_date": inv.due_date, "remaining": inv.remaining}
    item["days_overdue" if late > 0 else "days_until_due"] = late if late > 0 else -late
    return item


def _invoices(company, today, party_ids) -> dict:
    stmt = (db.select(Invoice.id, Invoice.direction, Invoice.invoice_number, Invoice.number_key,
                      Invoice.due_date, Invoice.total_ttc, Invoice.paid_amount, Invoice.currency,
                      Invoice.party_id, Party.name, Party.name_key)
            .join(Party, Party.id == Invoice.party_id)
            .where(Invoice.company_id == company.id, Invoice.status != InvoiceStatus.PAID.value,
                   Invoice.currency == company.settings.currency))
    if party_ids:
        stmt = stmt.where(Invoice.party_id.in_(party_ids))
    invoices, owners = [], {}
    for r in db.session.execute(stmt).all():
        remaining = d3(r.total_ttc) - d3(r.paid_amount)
        if remaining > 0:
            inv = OpenInvoice(r.id, r.direction, r.invoice_number, r.number_key, r.name, r.name_key,
                              r.due_date, remaining, r.currency)
            invoices.append(inv)
            owners[inv.id] = r.party_id

    result = {}
    for key, direction in (("receivables", InvoiceDirection.RECEIVABLE.value),
                           ("payables", InvoiceDirection.PAYABLE.value)):
        side = forecast_service._aging(invoices, direction, today)
        mine = [i for i in invoices if i.direction == direction]
        upcoming = sorted((i for i in mine if i.due_date >= today), key=lambda i: (i.due_date, -i.remaining))
        overdue = sorted((i for i in mine if i.due_date < today), key=lambda i: i.due_date)
        side.update({
            "pending_count": len(upcoming),
            "pending_total": sum((i.remaining for i in upcoming), ZERO),
            "upcoming": [_item(i, owners[i.id], today) for i in upcoming[:LIST_LIMIT]],
            "overdue": [_item(i, owners[i.id], today) for i in overdue[:LIST_LIMIT]],
        })
        result[key] = side
    return result


# --------------------------------------------------------------------------- prévision, risques, scénarios...
def _forecast(company, today, horizon):
    fc = forecast_service.forecast(company, ForecastOptions(horizon_days=horizon), today)
    horizons = forecast_service.horizons_summary(company, ForecastOptions(), today)
    events = [ev for entry in fc["timeline"] for ev in entry["events"]]
    settings = company.settings
    return {
        "horizon_days": horizon, "summary": fc["summary"],
        "points": [{k: e[k] for k in ("date", "balance", "inflow", "outflow")} for e in fc["timeline"]],
        "upcoming_events": events[:LIST_LIMIT],
        "horizons": horizons["horizons"],
        "thresholds": jsonable({"low": d3(settings.low_balance_threshold),
                                "critical": d3(settings.critical_balance_threshold)}),
        "assumptions": fc["assumptions"],
    }, fc["warnings"]


def _risks(company_id) -> dict:
    data = risk_service.summary(company_id)
    keys = ("id", "risk_type", "severity", "status", "title", "message", "last_detected_at")
    alerts = risk_service.list_alerts(company_id, 1, TOP, active=True).items
    data["top_alerts"] = [{k: a.to_dict()[k] for k in keys} for a in alerts]
    return data


def _simulations(company_id) -> dict:
    total = db.session.scalar(db.select(db.func.count(Simulation.id)).where(Simulation.company_id == company_id))
    latest = db.session.scalars(db.select(Simulation).where(Simulation.company_id == company_id)
                                .order_by(Simulation.created_at.desc()).limit(TOP)).all()
    return {"total": total, "latest": [s.to_dict(detail=False) for s in latest]}


def _recommendations(company_id) -> dict:
    run = recommendation_service.latest_run(company_id)
    counts = {status: n for status, n in db.session.execute(
        db.select(Recommendation.status, db.func.count(Recommendation.id))
        .where(Recommendation.company_id == company_id).group_by(Recommendation.status)).all()}
    items = db.session.scalars(
        db.select(Recommendation)
        .where(Recommendation.company_id == company_id,
               Recommendation.status.in_([RecommendationStatus.PROPOSED.value,
                                          RecommendationStatus.ACCEPTED.value]))
        .order_by(Recommendation.in_plan.desc(), Recommendation.priority).limit(TOP)).all()
    top = []
    for r in items:
        d = r.to_dict()
        top.append({**{k: d[k] for k in ("id", "title", "kind", "status", "priority", "simulated", "in_plan")},
                    "improvement": (d["simulation"] or {}).get("improvement")})
    latest = {**run.to_dict(detail=False), "plan_resolved": (run.plan or {}).get("resolved")} if run else None
    return {"latest_run": latest, "counts": counts, "top": top}


def _documents(company_id) -> dict:
    counts = {status: n for status, n in db.session.execute(
        db.select(Document.status, db.func.count(Document.id))
        .where(Document.company_id == company_id).group_by(Document.status)).all()}
    return {"counts": counts, "to_review": counts.get("PENDING_REVIEW", 0)}


# --------------------------------------------------------------------------- assemblage
def build(company, f: DashboardFilters, today: date | None = None) -> dict:
    today = today or date.today()
    warnings = []
    end = f.date_to or today
    if end > today:
        end = today
        warnings.append({"code": "PERIOD_CLAMPED", "message": "La fin de période a été ramenée à aujourd'hui."})
    start = f.date_from or end - timedelta(days=29)
    if start > end:
        raise ApiError("La date de début est postérieure à la date de fin.", 422, "invalid_period")
    if (end - start).days + 1 > MAX_PERIOD_DAYS:
        raise ApiError(f"La période ne peut pas dépasser {MAX_PERIOD_DAYS} jours.", 422, "invalid_period")

    supplier = _party(company.id, f.supplier_id, PartyKind.SUPPLIER.value, "Fournisseur")
    customer = _party(company.id, f.customer_id, PartyKind.CUSTOMER.value, "Client")
    horizon = f.horizon or company.settings.forecast_horizon_days

    position = forecast_service.position(company, today)
    forecast, forecast_warnings = _forecast(company, today, horizon)
    flows = _flows(company, today, start, end, f.category, warnings)
    invoices = _invoices(company, today, [p.id for p in (supplier, customer) if p])

    return jsonable({
        "as_of": today, "currency": company.settings.currency,
        "filters": {
            "date_from": start, "date_to": end, "horizon": horizon, "category": f.category,
            "supplier": {"id": supplier.id, "name": supplier.name} if supplier else None,
            "customer": {"id": customer.id, "name": customer.name} if customer else None,
        },
        "cash": {"balance": position["balance"], "net_position": position["net_position"],
                 "last_30_days": position["last_30_days"]},
        "flows": flows, "invoices": invoices, "forecast": forecast,
        "risks": _risks(company.id), "simulations": _simulations(company.id),
        "recommendations": _recommendations(company.id), "documents": _documents(company.id),
        "warnings": _dedupe(position["warnings"] + forecast_warnings + warnings),
    })


def filter_options(company) -> dict:
    cid = company.id

    def parties(kind):
        rows = db.session.execute(db.select(Party.id, Party.name).where(
            Party.company_id == cid, Party.kind == kind).order_by(Party.name).limit(500)).all()
        return [{"id": r.id, "name": r.name} for r in rows]

    categories = [c for (c,) in db.session.execute(
        db.select(Transaction.category).where(Transaction.company_id == cid, Transaction.category.is_not(None))
        .distinct().order_by(Transaction.category)).all()]
    if db.session.scalar(db.select(Transaction.id).where(
            Transaction.company_id == cid, Transaction.category.is_(None)).limit(1)) is not None:
        categories.append(series.UNCATEGORIZED)
    today = date.today()
    return jsonable({
        "suppliers": parties(PartyKind.SUPPLIER.value), "customers": parties(PartyKind.CUSTOMER.value),
        "categories": categories, "horizons": list(HORIZONS),
        "default_period": {"date_from": today - timedelta(days=29), "date_to": today},
    })