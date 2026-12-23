from flask import Blueprint, jsonify, request

from app.errors import ApiError
from app.extensions import limiter
from app.models import Role
from app.models.risk import AlertStatus
from app.risk.types import HIGH, LOW, MEDIUM
from app.schemas.risk import AlertNoteSchema, AnalyzeSchema
from app.services import risk_agent_service, risk_service
from app.utils.security import auth_required, current_user
from app.utils.validation import parse_optional_body

bp = Blueprint("risks", __name__, url_prefix="/api/v1/risks")

WRITERS = (Role.ADMIN, Role.FINANCIAL_MANAGER)


def _invalid(name, message):
    return ApiError("Paramètre invalide.", 422, "validation_error", [{"field": name, "message": message}])


def _page():
    page = max(request.args.get("page", 1, type=int), 1)
    per_page = min(max(request.args.get("per_page", 20, type=int), 1), 100)
    return page, per_page


def _choice(name, allowed):
    value = request.args.get(name)
    if not value:
        return None
    value = value.upper()
    if value not in allowed:
        raise _invalid(name, "Valeurs possibles : " + ", ".join(allowed))
    return value


def _paged(pagination, detail=None):
    kwargs = {} if detail is None else {"detail": detail}
    return jsonify({
        "items": [item.to_dict(**kwargs) for item in pagination.items],
        "page": pagination.page, "per_page": pagination.per_page,
        "total": pagination.total, "pages": pagination.pages,
    })


# --------------------------------------------------------------------------- analyses
@bp.post("/analyze")
@limiter.limit("10 per minute")
@auth_required(*WRITERS)
def analyze():
    actor = current_user()
    data = parse_optional_body(AnalyzeSchema)
    assessment = risk_service.analyze(actor.company, actor)
    if data.explain:
        risk_agent_service.request_explanation(assessment)
    return jsonify({"assessment": assessment.to_dict()}), 201


@bp.get("/assessments/latest")
@auth_required()
def latest():
    assessment = risk_service.latest_assessment(current_user().company_id)
    if assessment is None:
        raise ApiError("Aucune analyse de risques n'a encore été lancée.", 404, "not_found")
    return jsonify({"assessment": assessment.to_dict()})


@bp.get("/assessments")
@auth_required()
def list_assessments():
    page, per_page = _page()
    return _paged(risk_service.list_assessments(current_user().company_id, page, per_page), detail=False)


@bp.get("/assessments/<uuid:assessment_id>")
@auth_required()
def get_assessment(assessment_id):
    return jsonify({"assessment": risk_service.get_assessment_or_404(
        current_user().company_id, assessment_id).to_dict()})


@bp.post("/assessments/<uuid:assessment_id>/explain")
@auth_required(*WRITERS)
def explain(assessment_id):
    actor = current_user()
    assessment = risk_service.get_assessment_or_404(actor.company_id, assessment_id)
    risk_agent_service.request_explanation(assessment)
    return jsonify({"assessment": assessment.to_dict()}), 202


# --------------------------------------------------------------------------- alertes
@bp.get("/summary")
@auth_required()
def summary():
    return jsonify(risk_service.summary(current_user().company_id))


@bp.get("")
@auth_required()
def list_alerts():
    page, per_page = _page()
    active = request.args.get("active", "").lower() in ("1", "true", "yes")
    return _paged(risk_service.list_alerts(
        current_user().company_id, page, per_page,
        status=_choice("status", [s.value for s in AlertStatus]),
        severity=_choice("severity", [HIGH, MEDIUM, LOW]),
        risk_type=(request.args.get("type") or "").strip().upper() or None,
        active=active,
    ))


@bp.get("/<uuid:alert_id>")
@auth_required()
def get_alert(alert_id):
    return jsonify({"alert": risk_service.get_alert_or_404(current_user().company_id, alert_id).to_dict()})


@bp.post("/<uuid:alert_id>/acknowledge")
@auth_required(*WRITERS)
def acknowledge(alert_id):
    actor = current_user()
    alert = risk_service.get_alert_or_404(actor.company_id, alert_id)
    data = parse_optional_body(AlertNoteSchema)
    return jsonify({"alert": risk_service.acknowledge(actor, alert, data.note).to_dict()})


@bp.post("/<uuid:alert_id>/resolve")
@auth_required(*WRITERS)
def resolve(alert_id):
    actor = current_user()
    alert = risk_service.get_alert_or_404(actor.company_id, alert_id)
    data = parse_optional_body(AlertNoteSchema)
    return jsonify({"alert": risk_service.resolve(actor, alert, data.note).to_dict()})