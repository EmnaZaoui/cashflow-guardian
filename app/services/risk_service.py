"""Détection des risques : collecte des données, moteur de règles, persistance et cycle de vie des alertes."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from flask import current_app

from app.errors import ApiError
from app.extensions import db
from app.models import Invoice, Party, Transaction
from app.models.base import utcnow
from app.models.finance import InvoiceDirection, InvoiceStatus
from app.models.risk import AlertStatus, RiskAlert, RiskAssessment
from app.models.treasury import InvoicePayment
from app.risk.detectors import balance_on, overall_level, risk_score, run_detectors, stress_delay
from app.risk.types import HIGH, LOW, MEDIUM, RANK, CustomerHistory, RiskInput, RiskSettings
from app.services.balance_service import d3, effective_clause, resolve_balance
from app.services.forecast_service import ForecastOptions, _prepare, load_events, open_invoices
from app.treasury.engine import build_timeline, jsonable, summarize
from app.utils.db import commit_or_conflict

LOOKBACK_DAYS = 210          # 7 fenêtres de 30 jours
MAX_ROWS = 50000
MIN_HISTORY_DAYS = 119       # 4 fenêtres de 30 jours : la courante + 3 de référence
PROJECTION_HORIZONS = (7, 30)


# --------------------------------------------------------------------------- collecte
def _histories(company_id) -> list[CustomerHistory]:
    """Retard de règlement de chaque client : dernier règlement - échéance, par facture soldée."""
    last_paid = (
        db.select(InvoicePayment.invoice_id.label("invoice_id"),
                  db.func.max(InvoicePayment.paid_on).label("paid_on"))
        .where(InvoicePayment.company_id == company_id)
        .group_by(InvoicePayment.invoice_id)
        .subquery()
    )
    rows = db.session.execute(
        db.select(Party.name_key, Party.name, Invoice.due_date, last_paid.c.paid_on)
        .select_from(Invoice)
        .join(Party, Party.id == Invoice.party_id)
        .join(last_paid, last_paid.c.invoice_id == Invoice.id)
        .where(Invoice.company_id == company_id,
               Invoice.direction == InvoiceDirection.RECEIVABLE.value,
               Invoice.status == InvoiceStatus.PAID.value,
               Invoice.due_date_assumed.is_(False))
    ).all()
    delays, names = defaultdict(list), {}
    for key, name, due, paid_on in rows:
        delays[key].append((paid_on - due).days)
        names[key] = name
    return [CustomerHistory(key, names[key], tuple(values)) for key, values in delays.items()]


def _tx_rows(company_id, today: date, currency: str):
    """Mouvements réels (sans double comptage, cf. module 5) des 210 derniers jours."""
    clause, _ = effective_clause(company_id, today, currency)
    first = db.session.scalar(db.select(db.func.min(Transaction.tx_date)).where(clause))
    rows = []
    if first is not None:
        since = today - timedelta(days=LOOKBACK_DAYS - 1)
        found = db.session.execute(
            db.select(Transaction.tx_date, Transaction.amount, Transaction.category)
            .where(clause, Transaction.tx_date >= since).limit(MAX_ROWS)
        ).all()
        rows = [(r.tx_date, d3(r.amount), r.category) for r in found]
    return rows, first


def _deviation(company, today: date, currency: str):
    """Compare la dernière prévision ancienne (≥ 7 jours) au solde réellement constaté à sa date cible."""
    previous = db.session.scalars(
        db.select(RiskAssessment)
        .where(RiskAssessment.company_id == company.id,
               RiskAssessment.as_of <= today - timedelta(days=7),
               RiskAssessment.as_of >= today - timedelta(days=60),
               RiskAssessment.balance_known.is_(True))
        .order_by(RiskAssessment.as_of.desc(), RiskAssessment.created_at.desc()).limit(1)
    ).first()
    if previous is None or not previous.projections:
        return None
    for horizon in sorted(previous.projections, key=int, reverse=True):
        projection = previous.projections[horizon]
        target = date.fromisoformat(projection["date"])
        if target > today:
            continue
        actual = resolve_balance(company.id, target, currency)
        if not actual.known:
            return None
        opening = Decimal(str((previous.payload or {}).get("opening_balance", "0")))
        return {"assessment_id": str(previous.id), "as_of": previous.as_of, "target_date": target,
                "horizon_days": int(horizon), "predicted": Decimal(projection["balance"]),
                "actual": actual.amount, "opening": opening}
    return None


def build_input(company, today: date, rs: RiskSettings):
    horizon = company.settings.forecast_horizon_days
    currency, thresholds, balance, info, timeline = _prepare(
        company, ForecastOptions(horizon_days=horizon), today)
    base = summarize(balance.amount, timeline, today, horizon, thresholds)
    invoices = [i for i in open_invoices(company.id) if i.currency == currency]

    histories = _histories(company.id)
    delay = stress_delay(histories, rs)
    stress = None
    if any(i.direction == InvoiceDirection.RECEIVABLE.value for i in invoices):
        events, _ = load_events(
            company.id, today, ForecastOptions(horizon_days=horizon, receivable_delay_days=delay), currency)
        stress = summarize(balance.amount, build_timeline(balance.amount, today, horizon, events),
                           today, horizon, thresholds)

    rows, first = _tx_rows(company.id, today, currency)
    inp = RiskInput(
        today=today, currency=currency, horizon_days=horizon, balance=balance.amount,
        balance_known=balance.known, thresholds=thresholds,
        overdue_alert_days=company.settings.overdue_alert_days, invoices=invoices,
        timeline=timeline, base=base, stress=stress, stress_delay_days=delay,
        histories=histories, tx_rows=rows, first_tx_date=first,
        deviation=_deviation(company, today, currency),
    )

    warnings = list(balance.warnings) + list(info["warnings"])
    if not balance.known:
        warnings.append({"code": "BALANCE_RISKS_SKIPPED", "message": (
            "Solde inconnu : les risques qui dépendent du solde (liquidité, seuils, stress, "
            "regroupement, autonomie) ne sont pas évalués.")})
    if first is None or (today - first).days < MIN_HISTORY_DAYS:
        warnings.append({"code": "SHORT_HISTORY", "message": (
            "Moins de 4 mois de transactions : la détection des dépenses inhabituelles est inactive "
            "et celle de la baisse des liquidités est limitée.")})
    return inp, {"warnings": warnings, "balance": balance}


# --------------------------------------------------------------------------- analyse
def analyze(company, actor=None, today: date | None = None) -> RiskAssessment:
    today = today or date.today()
    rs = RiskSettings.from_mapping(current_app.config)
    inp, meta = build_input(company, today, rs)
    risks = run_detectors(inp, rs)
    risk_dicts = jsonable(risks)

    projections = {}
    if inp.balance_known:
        for horizon in PROJECTION_HORIZONS:
            if horizon <= inp.horizon_days:
                day = today + timedelta(days=horizon)
                projections[str(horizon)] = {
                    "date": day.isoformat(),
                    "balance": f"{balance_on(inp.timeline, inp.balance, day):.3f}",
                }

    assessment = RiskAssessment(
        company_id=company.id, as_of=today, horizon_days=inp.horizon_days,
        level=overall_level(risks), score=risk_score(risks), risk_count=len(risks),
        balance_known=inp.balance_known, warnings=jsonable(meta["warnings"]),
        payload={
            "risks": risk_dicts,
            "summary": jsonable(inp.base),
            "stress": jsonable(inp.stress),
            "stress_delay_days": inp.stress_delay_days,
            "balance": jsonable(meta["balance"]),
            "opening_balance": f"{inp.balance:.3f}",
        },
        projections=projections,
        created_by_id=actor.id if actor else None,
    )
    db.session.add(assessment)
    db.session.flush()
    _sync_alerts(company.id, assessment, risk_dicts)
    commit_or_conflict("Une analyse est déjà en cours pour cette entreprise. Réessaie.")
    return assessment


# --------------------------------------------------------------------------- alertes (cycle de vie)
def _apply(alert: RiskAlert, risk: dict, assessment, now) -> None:
    alert.risk_type = risk["type"]
    alert.severity = risk["severity"]
    alert.title = risk["title"][:200]
    alert.message = risk["message"]
    alert.rule = risk.get("rule")
    alert.metrics = risk.get("metrics")
    alert.evidence = risk.get("evidence")
    alert.last_detected_at = now
    alert.last_assessment_id = assessment.id


def _sync_alerts(company_id, assessment, risk_dicts) -> None:
    now = utcnow()
    existing = {a.fingerprint: a for a in db.session.scalars(
        db.select(RiskAlert).where(RiskAlert.company_id == company_id))}
    seen = set()

    for risk in risk_dicts:
        fingerprint = risk["fingerprint"]
        seen.add(fingerprint)
        alert = existing.get(fingerprint)
        if alert is None:
            alert = RiskAlert(company_id=company_id, fingerprint=fingerprint,
                              status=AlertStatus.OPEN.value, first_detected_at=now, reopen_count=0)
            _apply(alert, risk, assessment, now)
            db.session.add(alert)
            continue
        escalated = RANK[risk["severity"]] > RANK[alert.severity]
        if alert.status == AlertStatus.RESOLVED.value:
            alert.reopen_count += 1
            reopen = True
        else:
            reopen = alert.status == AlertStatus.ACKNOWLEDGED.value and escalated
        if reopen:
            alert.status = AlertStatus.OPEN.value
            alert.acknowledged_by_id = alert.acknowledged_at = None
            alert.resolved_by_id = alert.resolved_at = alert.resolution = None
        _apply(alert, risk, assessment, now)

    for fingerprint, alert in existing.items():
        if fingerprint not in seen and alert.status != AlertStatus.RESOLVED.value:
            alert.status = AlertStatus.RESOLVED.value
            alert.resolved_at, alert.resolved_by_id, alert.resolution = now, None, "AUTO"


def _paginate(stmt, page, per_page):
    return db.paginate(stmt, page=page, per_page=per_page, max_per_page=100, error_out=False)


def list_alerts(company_id, page, per_page, status=None, severity=None, risk_type=None, active=False):
    stmt = db.select(RiskAlert).where(RiskAlert.company_id == company_id)
    if active:
        stmt = stmt.where(RiskAlert.status != AlertStatus.RESOLVED.value)
    if status:
        stmt = stmt.where(RiskAlert.status == status)
    if severity:
        stmt = stmt.where(RiskAlert.severity == severity)
    if risk_type:
        stmt = stmt.where(RiskAlert.risk_type == risk_type)
    rank = db.case({HIGH: 3, MEDIUM: 2, LOW: 1}, value=RiskAlert.severity, else_=0)
    return _paginate(stmt.order_by(rank.desc(), RiskAlert.last_detected_at.desc()), page, per_page)


def get_alert_or_404(company_id, alert_id) -> RiskAlert:
    alert = db.session.scalar(db.select(RiskAlert).where(
        RiskAlert.id == alert_id, RiskAlert.company_id == company_id))
    if alert is None:
        raise ApiError("Alerte introuvable.", 404, "not_found")
    return alert


def acknowledge(actor, alert: RiskAlert, note) -> RiskAlert:
    if alert.status != AlertStatus.OPEN.value:
        raise ApiError("Seule une alerte ouverte peut être prise en compte.", 409, "invalid_status_transition")
    alert.status = AlertStatus.ACKNOWLEDGED.value
    alert.acknowledged_by_id, alert.acknowledged_at, alert.note = actor.id, utcnow(), note
    commit_or_conflict()
    return alert


def resolve(actor, alert: RiskAlert, note) -> RiskAlert:
    if alert.status == AlertStatus.RESOLVED.value:
        raise ApiError("Cette alerte est déjà résolue.", 409, "invalid_status_transition")
    alert.status = AlertStatus.RESOLVED.value
    alert.resolved_by_id, alert.resolved_at, alert.resolution = actor.id, utcnow(), "MANUAL"
    alert.note = note or alert.note
    commit_or_conflict()
    return alert


# --------------------------------------------------------------------------- analyses
def latest_assessment(company_id) -> RiskAssessment | None:
    return db.session.scalars(
        db.select(RiskAssessment).where(RiskAssessment.company_id == company_id)
        .order_by(RiskAssessment.as_of.desc(), RiskAssessment.created_at.desc()).limit(1)).first()


def get_assessment_or_404(company_id, assessment_id) -> RiskAssessment:
    assessment = db.session.scalar(db.select(RiskAssessment).where(
        RiskAssessment.id == assessment_id, RiskAssessment.company_id == company_id))
    if assessment is None:
        raise ApiError("Analyse introuvable.", 404, "not_found")
    return assessment


def list_assessments(company_id, page, per_page):
    stmt = (db.select(RiskAssessment).where(RiskAssessment.company_id == company_id)
            .order_by(RiskAssessment.as_of.desc(), RiskAssessment.created_at.desc()))
    return _paginate(stmt, page, per_page)


def summary(company_id) -> dict:
    rows = db.session.execute(
        db.select(RiskAlert.severity, db.func.count(RiskAlert.id))
        .where(RiskAlert.company_id == company_id, RiskAlert.status != AlertStatus.RESOLVED.value)
        .group_by(RiskAlert.severity)
    ).all()
    counts = {HIGH: 0, MEDIUM: 0, LOW: 0}
    counts.update({severity: n for severity, n in rows})
    latest = latest_assessment(company_id)
    return {
        "active_alerts": {**counts, "total": sum(counts.values())},
        "level": latest.level if latest else None,
        "latest_assessment": latest.to_dict(detail=False) if latest else None,
    }