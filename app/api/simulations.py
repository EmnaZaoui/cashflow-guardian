from flask import Blueprint, jsonify, request

from app.errors import ApiError
from app.extensions import limiter
from app.models import Role
from app.schemas.simulation import SCENARIO_CATALOG, SimulationSchema
from app.services import simulation_service
from app.utils.security import auth_required, current_user
from app.utils.validation import parse_body

bp = Blueprint("simulations", __name__, url_prefix="/api/v1/simulations")


def _page():
    page = max(request.args.get("page", 1, type=int), 1)
    per_page = min(max(request.args.get("per_page", 20, type=int), 1), 100)
    return page, per_page


@bp.get("/scenario-types")
@auth_required()
def scenario_types():
    return jsonify({"items": SCENARIO_CATALOG})


@bp.post("")
@limiter.limit("30 per minute")
@auth_required()
def run_simulation():
    """Calcul pur : tous les rôles peuvent tester des hypothèses (rien n'est modifié sans `save`)."""
    actor = current_user()
    spec = parse_body(SimulationSchema)
    result = simulation_service.run(actor.company, spec, actor)
    return jsonify({"simulation": result}), (201 if result["saved"] else 200)


@bp.get("")
@auth_required()
def list_simulations():
    page, per_page = _page()
    pagination = simulation_service.list_saved(current_user().company_id, page, per_page)
    return jsonify({
        "items": [s.to_dict(detail=False) for s in pagination.items],
        "page": pagination.page, "per_page": pagination.per_page,
        "total": pagination.total, "pages": pagination.pages,
    })


@bp.get("/<uuid:sim_id>")
@auth_required()
def get_simulation(sim_id):
    record = simulation_service.get_saved_or_404(current_user().company_id, sim_id)
    return jsonify({"simulation": record.to_dict()})


@bp.delete("/<uuid:sim_id>")
@auth_required()
def delete_simulation(sim_id):
    actor = current_user()
    record = simulation_service.get_saved_or_404(actor.company_id, sim_id)
    privileged = actor.role in (Role.ADMIN.value, Role.FINANCIAL_MANAGER.value)
    if not privileged and record.created_by_id != actor.id:
        raise ApiError("Accès refusé : tu ne peux supprimer que tes propres scénarios.", 403, "forbidden")
    simulation_service.delete_saved(record)
    return "", 204