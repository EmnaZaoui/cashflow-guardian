import uuid

from flask import Blueprint, jsonify, request

from app.errors import ApiError
from app.extensions import limiter
from app.models import Role
from app.models.recommendation import RecommendationStatus
from app.schemas.recommendation import DecisionSchema, GenerateSchema
from app.services import recommendation_service
from app.utils.security import auth_required, current_user
from app.utils.validation import parse_optional_body

bp = Blueprint("recommendations", __name__, url_prefix="/api/v1/recommendations")

WRITERS = (Role.ADMIN, Role.FINANCIAL_MANAGER)


def _invalid(name, message):
    return ApiError("Paramètre invalide.", 422, "validation_error", [{"field": name, "message": message}])


def _page():
    page = max(request.args.get("page", 1, type=int), 1)
    per_page = min(max(request.args.get("per_page", 20, type=int), 1), 100)
    return page, per_page


def _uuid_arg(name):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        raise _invalid(name, "Identifiant invalide.")


def _status_arg():
    value = request.args.get("status")
    if not value:
        return None
    allowed = [s.value for s in RecommendationStatus]
    if value.upper() not in allowed:
        raise _invalid("status", "Valeurs possibles : " + ", ".join(allowed))
    return value.upper()


def _paged(pagination, detail=None):
    kwargs = {} if detail is None else {"detail": detail}
    return jsonify({
        "items": [item.to_dict(**kwargs) for item in pagination.items],
        "page": pagination.page, "per_page": pagination.per_page,
        "total": pagination.total, "pages": pagination.pages,
    })


# --------------------------------------------------------------------------- générations
@bp.post("/generate")
@limiter.limit("10 per minute")
@auth_required(*WRITERS)
def generate():
    actor = current_user()
    data = parse_optional_body(GenerateSchema)
    run = recommendation_service.generate(actor.company, actor)
    if data.explain:
        recommendation_service.request_explanation(run)
    return jsonify({"run": run.to_dict()}), 201


@bp.get("/runs/latest")
@auth_required()
def latest_run():
    run = recommendation_service.latest_run(current_user().company_id)
    if run is None:
        raise ApiError("Aucune recommandation n'a encore été générée.", 404, "not_found")
    return jsonify({"run": run.to_dict()})


@bp.get("/runs")
@auth_required()
def list_runs():
    page, per_page = _page()
    return _paged(recommendation_service.list_runs(current_user().company_id, page, per_page), detail=False)


@bp.get("/runs/<uuid:run_id>")
@auth_required()
def get_run(run_id):
    return jsonify({"run": recommendation_service.get_run_or_404(current_user().company_id, run_id).to_dict()})


@bp.post("/runs/<uuid:run_id>/explain")
@auth_required(*WRITERS)
def explain(run_id):
    actor = current_user()
    run = recommendation_service.get_run_or_404(actor.company_id, run_id)
    recommendation_service.request_explanation(run)
    return jsonify({"run": run.to_dict()}), 202


# --------------------------------------------------------------------------- recommandations
@bp.get("")
@auth_required()
def list_items():
    page, per_page = _page()
    active = request.args.get("active", "").lower() in ("1", "true", "yes")
    return _paged(recommendation_service.list_items(
        current_user().company_id, page, per_page,
        status=_status_arg(), run_id=_uuid_arg("run_id"),
        kind=(request.args.get("kind") or "").strip().upper() or None, active=active))


@bp.get("/<uuid:item_id>")
@auth_required()
def get_item(item_id):
    item = recommendation_service.get_item_or_404(current_user().company_id, item_id)
    return jsonify({"recommendation": item.to_dict()})


@bp.post("/<uuid:item_id>/accept")
@auth_required(*WRITERS)
def accept(item_id):
    actor = current_user()
    item = recommendation_service.get_item_or_404(actor.company_id, item_id)
    data = parse_optional_body(DecisionSchema)
    item = recommendation_service.decide(actor, item, RecommendationStatus.ACCEPTED.value, data.note)
    return jsonify({"recommendation": item.to_dict()})


@bp.post("/<uuid:item_id>/reject")
@auth_required(*WRITERS)
def reject(item_id):
    actor = current_user()
    item = recommendation_service.get_item_or_404(actor.company_id, item_id)
    data = parse_optional_body(DecisionSchema)
    item = recommendation_service.decide(actor, item, RecommendationStatus.REJECTED.value, data.note)
    return jsonify({"recommendation": item.to_dict()})