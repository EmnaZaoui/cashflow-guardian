"""Recommandations : génération (agent + simulateur), décisions humaines, justification par le LLM local."""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from flask import current_app

from app.errors import ApiError
from app.extensions import db
from app.extraction.settings import ExtractionSettings
from app.models.base import utcnow
from app.models.recommendation import Recommendation, RecommendationRun, RecommendationStatus
from app.models.risk import ExplanationStatus
from app.models.treasury import RecurringFlow
from app.recommendation.agent import AgentTools, run_narration, run_plan
from app.recommendation.engine import FlowInfo, RecoInput, RecoSettings
from app.risk.detectors import run_detectors
from app.risk.types import RiskSettings
from app.services import risk_service, simulation_service
from app.services.balance_service import ZERO, d3
from app.services.forecast_service import ForecastOptions
from app.simulation import engine as sim
from app.treasury.engine import jsonable
from app.utils.db import commit_or_conflict

log = logging.getLogger(__name__)
STALE_MINUTES = 10
MAX_NARRATED = 8

_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reco-agent")
        return _executor


# --------------------------------------------------------------------------- génération
def generate(company, actor=None, today: date | None = None) -> RecommendationRun:
    today = today or date.today()
    rs = RiskSettings.from_mapping(current_app.config)
    risk_inp, meta = risk_service.build_input(company, today, rs)
    risks = jsonable(run_detectors(risk_inp, rs))

    # Référence : prévision de base, ou scénario « clients en retard » si seule cette hypothèse pose problème
    floor = max(risk_inp.thresholds.low, ZERO)
    stress = risk_inp.stress
    stress_mode = bool(risk_inp.balance_known and risk_inp.base["min_balance"] >= floor
                       and stress and stress["min_balance"] < floor)
    delay = risk_inp.stress_delay_days if stress_mode else 0
    opts = ForecastOptions(horizon_days=risk_inp.horizon_days, receivable_delay_days=delay)
    prep = simulation_service.prepare(company, opts, today)

    flows = [FlowInfo(id=str(f.id), label=f.label, direction=f.direction, amount=d3(f.amount),
                      category=f.category, frequency=f.frequency)
             for f in db.session.scalars(db.select(RecurringFlow).where(
                 RecurringFlow.company_id == company.id, RecurringFlow.is_active.is_(True)))]
    inp = RecoInput(
        ctx=prep.ctx, events=prep.events, flows=flows, risks=risks,
        reference="STRESS" if stress_mode else "BASE", stress_delay_days=delay,
        balance_known=risk_inp.balance_known, settings=RecoSettings.from_mapping(current_app.config))
    tools = AgentTools(simulate=lambda actions: sim.simulate(prep.ctx, prep.events, actions))
    result = run_plan(inp, tools)

    warnings = ([{"code": "SIMULATION", "message": w} for w in result["warnings"]]
                + [w for w in meta["warnings"] if w.get("code") != "SHORT_HISTORY"])
    run = RecommendationRun(
        company_id=company.id, as_of=today, horizon_days=risk_inp.horizon_days, reference=inp.reference,
        outcome=result["outcome"], summary=result["summary"],
        situation=jsonable({**result["diagnosis"], "currency": prep.ctx.currency,
                            "opening_balance": prep.ctx.opening, "balance_known": inp.balance_known}),
        plan=jsonable(result["plan"]),
        risks=[{"type": r["type"], "severity": r["severity"], "title": r["title"]} for r in risks],
        warnings=jsonable(warnings),
        created_by_id=actor.id if actor else None)
    db.session.add(run)
    db.session.flush()

    # les propositions non traitées des générations précédentes sont remplacées
    db.session.execute(
        db.update(Recommendation)
        .where(Recommendation.company_id == company.id,
               Recommendation.status == RecommendationStatus.PROPOSED.value,
               Recommendation.run_id != run.id)
        .values(status=RecommendationStatus.SUPERSEDED.value))

    for rec in jsonable(result["recommendations"]):
        db.session.add(Recommendation(
            run_id=run.id, company_id=company.id, key=rec["key"][:120], kind=rec["kind"],
            priority=rec["priority"], title=rec["title"][:250], rationale=rec["rationale"],
            actions=[{k: v for k, v in action.items() if v is not None} for action in rec["actions"]],
            facts=rec["facts"], simulated=rec["simulated"], in_plan=rec["in_plan"],
            simulation=rec["simulation"]))
    commit_or_conflict("Une génération est déjà en cours pour cette entreprise. Réessaie.")
    return run


# --------------------------------------------------------------------------- lecture
def _paginate(stmt, page, per_page):
    return db.paginate(stmt, page=page, per_page=per_page, max_per_page=100, error_out=False)


def latest_run(company_id) -> RecommendationRun | None:
    return db.session.scalars(
        db.select(RecommendationRun).where(RecommendationRun.company_id == company_id)
        .order_by(RecommendationRun.as_of.desc(), RecommendationRun.created_at.desc()).limit(1)).first()


def get_run_or_404(company_id, run_id) -> RecommendationRun:
    run = db.session.scalar(db.select(RecommendationRun).where(
        RecommendationRun.id == run_id, RecommendationRun.company_id == company_id))
    if run is None:
        raise ApiError("Génération introuvable.", 404, "not_found")
    return run


def list_runs(company_id, page, per_page):
    stmt = (db.select(RecommendationRun).where(RecommendationRun.company_id == company_id)
            .order_by(RecommendationRun.as_of.desc(), RecommendationRun.created_at.desc()))
    return _paginate(stmt, page, per_page)


def list_items(company_id, page, per_page, status=None, run_id=None, kind=None, active=False):
    stmt = db.select(Recommendation).where(Recommendation.company_id == company_id)
    if active:
        stmt = stmt.where(Recommendation.status.in_(
            [RecommendationStatus.PROPOSED.value, RecommendationStatus.ACCEPTED.value]))
    if status:
        stmt = stmt.where(Recommendation.status == status)
    if run_id:
        stmt = stmt.where(Recommendation.run_id == run_id)
    if kind:
        stmt = stmt.where(Recommendation.kind == kind)
    return _paginate(stmt.order_by(Recommendation.created_at.desc(), Recommendation.priority), page, per_page)


def get_item_or_404(company_id, item_id) -> Recommendation:
    item = db.session.scalar(db.select(Recommendation).where(
        Recommendation.id == item_id, Recommendation.company_id == company_id))
    if item is None:
        raise ApiError("Recommandation introuvable.", 404, "not_found")
    return item


def decide(actor, item: Recommendation, decision: str, note) -> Recommendation:
    """Décision humaine. N'exécute AUCUNE opération financière : elle trace seulement le choix."""
    if item.status != RecommendationStatus.PROPOSED.value:
        raise ApiError(f"Décision impossible : la recommandation est {item.status}.", 409,
                       "invalid_status_transition")
    item.status = decision
    item.decided_by_id, item.decided_at, item.decision_note = actor.id, utcnow(), note
    commit_or_conflict()
    return item


# --------------------------------------------------------------------------- justification (LLM local)
def _narration_facts(run: RecommendationRun, items) -> dict:
    situation = run.situation or {}
    plan = run.plan or {}
    recs = []
    for index, item in enumerate(items[:MAX_NARRATED], start=1):
        entry = {"ref": f"R{index}", "type": item.kind, "title": item.title,
                 "in_plan": item.in_plan, "facts": item.facts or {}}
        simulation = item.simulation or {}
        if simulation:
            entry["result"] = {
                "min_balance_before": simulation["before"]["min_balance"],
                "min_balance_after": simulation["after"]["min_balance"],
                "resolves_deficit": simulation["resolves"],
            }
        recs.append(entry)
    facts = {
        "situation": {k: situation.get(k) for k in (
            "currency", "horizon_days", "reference", "stress_delay_days", "needs_action",
            "needed", "trouble_date", "min_balance", "min_balance_date", "status")},
        "recommendations": recs,
    }
    if plan:
        facts["plan"] = {
            "resolved": plan["resolved"], "actions": len(plan["keys"]),
            "min_balance_before": plan["before"]["min_balance"],
            "min_balance_after": plan["after"]["min_balance"], "residual_gap": plan["residual_gap"],
        }
    return jsonable(facts)


def _claim(run_id) -> bool:
    cutoff = utcnow() - timedelta(minutes=STALE_MINUTES)
    result = db.session.execute(
        db.update(RecommendationRun)
        .where(RecommendationRun.id == run_id,
               db.or_(RecommendationRun.explanation_status != ExplanationStatus.PENDING.value,
                      RecommendationRun.explanation_requested_at < cutoff))
        .values(explanation_status=ExplanationStatus.PENDING.value, explanation_requested_at=utcnow()))
    db.session.commit()
    return result.rowcount == 1


def _run_narration(run_id) -> None:
    """Ne lève jamais : un échec met l'explication à FAILED sans toucher aux recommandations."""
    try:
        run = db.session.get(RecommendationRun, run_id)
        if run is None:
            return
        items = list(db.session.scalars(
            db.select(Recommendation).where(Recommendation.run_id == run_id)
            .order_by(Recommendation.priority)))
        facts = _narration_facts(run, items)
        result = run_narration(facts, ExtractionSettings.from_mapping(current_app.config))

        refs = {f"R{i}": item for i, item in enumerate(items[:MAX_NARRATED], start=1)}
        for item in items:
            item.llm_text = None
        mapped = []
        for explanation in result["explanations"]:
            item = refs.get(explanation["ref"])
            if item is not None:
                item.llm_text = explanation["text"]
                mapped.append({"key": item.key, "ref": explanation["ref"], "text": explanation["text"]})
        run.explanation = {"summary": result["summary"], "llm_used": result["llm_used"],
                           "items": mapped, "warnings": result["warnings"], "trace": result["trace"]}
        run.explanation_status = ExplanationStatus.DONE.value
        db.session.commit()
    except Exception:  
        log.exception("Échec de la justification de la génération %s", run_id)
        db.session.rollback()
        failed = db.session.get(RecommendationRun, run_id)
        if failed is not None:
            failed.explanation = {"error": "La justification n'a pas pu être générée (voir les logs du serveur)."}
            failed.explanation_status = ExplanationStatus.FAILED.value
            db.session.commit()


def request_explanation(run: RecommendationRun) -> RecommendationRun:
    run_id = run.id
    if not _claim(run_id):
        raise ApiError("Une justification est déjà en cours pour cette génération.", 409,
                       "explanation_in_progress")
    if not current_app.config.get("RECO_EXPLAIN_ASYNC", True):
        _run_narration(run_id)
    else:
        app = current_app._get_current_object()

        def job():
            with app.app_context():
                _run_narration(run_id)

        _get_executor().submit(job)
    return run