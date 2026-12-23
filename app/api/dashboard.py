import uuid
from datetime import date

from flask import Blueprint, Response, jsonify, request

from app.errors import ApiError
from app.extensions import limiter
from app.services import dashboard_service, report_service
from app.services.dashboard_service import DashboardFilters
from app.treasury.engine import HORIZONS
from app.utils.security import auth_required, current_user

bp = Blueprint("dashboard", __name__, url_prefix="/api/v1")


def _invalid(name, message):
    return ApiError("Paramètre invalide.", 422, "validation_error", [{"field": name, "message": message}])


def _date_arg(name):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _invalid(name, "Format attendu : AAAA-MM-JJ.")


def _uuid_arg(name):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        raise _invalid(name, "Identifiant invalide.")


def _horizon_arg():
    value = request.args.get("horizon")
    if not value:
        return None
    if not value.isdigit() or int(value) not in HORIZONS:
        raise _invalid("horizon", "Valeurs possibles : " + ", ".join(str(h) for h in HORIZONS))
    return int(value)


def _filters() -> DashboardFilters:
    category = (request.args.get("category") or "").strip() or None
    if category and len(category) > 100:
        raise _invalid("category", "100 caractères maximum.")
    return DashboardFilters(
        date_from=_date_arg("date_from"), date_to=_date_arg("date_to"),
        supplier_id=_uuid_arg("supplier_id"), customer_id=_uuid_arg("customer_id"),
        category=category, horizon=_horizon_arg())


@bp.get("/dashboard")
@auth_required()
def dashboard():
    return jsonify(dashboard_service.build(current_user().company, _filters()))


@bp.get("/dashboard/filters")
@auth_required()
def filter_options():
    return jsonify(dashboard_service.filter_options(current_user().company))


@bp.get("/reports/financial.pdf")
@limiter.limit("10 per minute")
@auth_required()
def financial_report():
    actor = current_user()
    pdf, filename = report_service.financial_pdf(actor.company, actor, _filters())
    inline = request.args.get("inline", "").lower() in ("1", "true", "yes")
    response = Response(pdf, mimetype="application/pdf")
    response.headers["Content-Disposition"] = f'{"inline" if inline else "attachment"}; filename="{filename}"'
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response