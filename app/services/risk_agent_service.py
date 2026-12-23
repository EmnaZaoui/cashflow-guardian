"""Exécution du Risk Detection Agent sur une analyse (outils = requêtes en base, asynchrone)."""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from flask import current_app

from app.errors import ApiError
from app.extensions import db
from app.extraction.settings import ExtractionSettings
from app.models import Company
from app.models.base import utcnow
from app.models.finance import InvoiceDirection
from app.models.risk import ExplanationStatus, RiskAssessment
from app.risk.agent import AgentTools, run_agent
from app.services.balance_service import ZERO
from app.services.forecast_service import open_invoices
from app.treasury.engine import jsonable

log = logging.getLogger(__name__)
STALE_MINUTES = 10

_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="risk-agent")
        return _executor


# --------------------------------------------------------------------------- outils de l'agent
def _tools(company) -> AgentTools:
    currency = company.settings.currency

    def invoices():
        return [i for i in open_invoices(company.id) if i.currency == currency]

    def receivables_by_customer() -> list:
        groups: dict = {}
        today = date.today()
        for inv in invoices():
            if inv.direction != InvoiceDirection.RECEIVABLE.value:
                continue
            g = groups.setdefault(inv.party_key, {"customer": inv.party_name, "total": ZERO, "count": 0,
                                                  "overdue_total": ZERO, "next_due_date": None})
            g["total"] += inv.remaining
            g["count"] += 1
            if inv.due_date < today:
                g["overdue_total"] += inv.remaining
            elif g["next_due_date"] is None or inv.due_date < g["next_due_date"]:
                g["next_due_date"] = inv.due_date
        return jsonable(sorted(groups.values(), key=lambda g: g["total"], reverse=True))

    def overdue_invoices() -> list:
        today = date.today()
        late = [i for i in invoices() if i.due_date < today]
        late.sort(key=lambda i: i.remaining, reverse=True)
        return jsonable([{
            "direction": i.direction, "party": i.party_name, "number": i.number,
            "due_date": i.due_date, "days_overdue": (today - i.due_date).days, "remaining": i.remaining,
        } for i in late[:20]])

    return AgentTools(receivables_by_customer, overdue_invoices)


def _context(company, assessment: RiskAssessment) -> dict:
    balance = (assessment.payload or {}).get("balance") or {}
    return jsonable({
        "as_of": assessment.as_of,
        "currency": company.settings.currency,
        "horizon_days": assessment.horizon_days,
        "balance_known": assessment.balance_known,
        "balance": balance.get("amount") if assessment.balance_known else None,
        "low_threshold": company.settings.low_balance_threshold,
        "critical_threshold": company.settings.critical_balance_threshold,
    })


# --------------------------------------------------------------------------- exécution
def _claim(assessment_id) -> bool:
    """Passe l'explication à PENDING de façon atomique (ou reprend une demande restée bloquée)."""
    cutoff = utcnow() - timedelta(minutes=STALE_MINUTES)
    result = db.session.execute(
        db.update(RiskAssessment)
        .where(RiskAssessment.id == assessment_id,
               db.or_(RiskAssessment.explanation_status != ExplanationStatus.PENDING.value,
                      RiskAssessment.explanation_requested_at < cutoff))
        .values(explanation_status=ExplanationStatus.PENDING.value, explanation_requested_at=utcnow())
    )
    db.session.commit()
    return result.rowcount == 1


def _run(assessment_id) -> None:
    """Ne lève jamais : un échec met l'explication à FAILED sans toucher aux risques."""
    try:
        assessment = db.session.get(RiskAssessment, assessment_id)
        if assessment is None:
            return
        company = db.session.get(Company, assessment.company_id)
        result = run_agent(
            list((assessment.payload or {}).get("risks", [])),
            _context(company, assessment),
            _tools(company),
            ExtractionSettings.from_mapping(current_app.config),
        )
        assessment.explanation = result
        assessment.explanation_status = ExplanationStatus.DONE.value
        db.session.commit()
    except Exception:  # noqa: BLE001
        log.exception("Échec de l'explication de l'analyse %s", assessment_id)
        db.session.rollback()
        failed = db.session.get(RiskAssessment, assessment_id)
        if failed is not None:
            failed.explanation = {"error": "L'explication n'a pas pu être générée (voir les logs du serveur)."}
            failed.explanation_status = ExplanationStatus.FAILED.value
            db.session.commit()


def request_explanation(assessment: RiskAssessment, force_sync: bool = False) -> RiskAssessment:
    assessment_id = assessment.id
    if not _claim(assessment_id):
        raise ApiError("Une explication est déjà en cours pour cette analyse.", 409, "explanation_in_progress")
    if force_sync or not current_app.config.get("RISK_EXPLAIN_ASYNC", True):
        _run(assessment_id)
    else:
        app = current_app._get_current_object()

        def job():
            with app.app_context():
                _run(assessment_id)

        _get_executor().submit(job)
    return assessment