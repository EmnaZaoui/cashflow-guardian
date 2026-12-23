from datetime import date

from flask import Blueprint, jsonify, request

from app.errors import ApiError
from app.models import Role
from app.schemas.treasury import (
    ApplyMatchesSchema, BalanceSnapshotSchema, PaymentCreateSchema,
    RecurringFlowCreateSchema, RecurringFlowUpdateSchema,
)
from app.services import (
    balance_service, forecast_service, payment_service, reconciliation_service, recurring_service,
)
from app.services.forecast_service import ForecastOptions
from app.treasury.engine import HORIZONS, jsonable
from app.utils.security import auth_required, current_user
from app.utils.validation import parse_body

bp = Blueprint("treasury", __name__, url_prefix="/api/v1")

WRITERS = (Role.ADMIN, Role.FINANCIAL_MANAGER)


def _invalid(name, message):
    return ApiError("Paramètre invalide.", 422, "validation_error", [{"field": name, "message": message}])


def _int_arg(name, default, low, high):
    raw = request.args.get(name)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except ValueError:
        raise _invalid(name, f"Entier entre {low} et {high} attendu.")
    if not low <= value <= high:
        raise _invalid(name, f"Entier entre {low} et {high} attendu.")
    return value


def _bool_arg(name, default):
    raw = request.args.get(name)
    if raw in (None, ""):
        return default
    if raw.lower() in ("1", "true", "yes"):
        return True
    if raw.lower() in ("0", "false", "no"):
        return False
    raise _invalid(name, "Booléen attendu (true / false).")


def _options(company) -> ForecastOptions:
    horizon = _int_arg("horizon", company.settings.forecast_horizon_days, 1, 365)
    if horizon not in HORIZONS:
        raise _invalid("horizon", "Valeurs possibles : " + ", ".join(str(h) for h in HORIZONS))
    return ForecastOptions(
        horizon_days=horizon,
        receivable_delay_days=_int_arg("receivable_delay_days", 0, 0, 365),
        payable_delay_days=_int_arg("payable_delay_days", 0, 0, 365),
        include_overdue_receivables=_bool_arg("include_overdue_receivables", False),
        include_recurring=_bool_arg("include_recurring", True),
    )


# --------------------------------------------------------------------------- trésorerie réelle
@bp.get("/treasury/position")
@auth_required()
def position():
    return jsonify(forecast_service.position(current_user().company))


@bp.get("/treasury/balance")
@auth_required()
def get_balance():
    company = current_user().company
    info = balance_service.resolve_balance(company.id, date.today(), company.settings.currency)
    return jsonify({"balance": jsonable(info)})


@bp.post("/treasury/balance")
@auth_required(*WRITERS)
def set_balance():
    actor = current_user()
    data = parse_body(BalanceSnapshotSchema)
    snapshot = balance_service.create_snapshot(actor, actor.company_id, data.amount, data.as_of, data.note)
    info = balance_service.resolve_balance(actor.company_id, date.today(), actor.company.settings.currency)
    return jsonify({"snapshot": snapshot.to_dict(), "balance": jsonable(info)}), 201


@bp.get("/treasury/balance/snapshots")
@auth_required()
def list_snapshots():
    items = balance_service.list_snapshots(current_user().company_id)
    return jsonify({"items": [s.to_dict() for s in items]})


@bp.delete("/treasury/balance/snapshots/<uuid:snapshot_id>")
@auth_required(*WRITERS)
def delete_snapshot(snapshot_id):
    balance_service.delete_snapshot(current_user().company_id, snapshot_id)
    return "", 204


# --------------------------------------------------------------------------- prévisions
@bp.get("/treasury/forecast")
@auth_required()
def get_forecast():
    company = current_user().company
    return jsonify(forecast_service.forecast(company, _options(company)))


@bp.get("/treasury/forecast/summary")
@auth_required()
def get_forecast_summary():
    company = current_user().company
    return jsonify(forecast_service.horizons_summary(company, _options(company)))


# --------------------------------------------------------------------------- flux récurrents
@bp.get("/recurring-flows")
@auth_required()
def list_recurring():
    active = _bool_arg("is_active", None)
    items = recurring_service.list_flows(current_user().company_id, active)
    return jsonify({"items": [f.to_dict() for f in items]})


@bp.post("/recurring-flows")
@auth_required(*WRITERS)
def create_recurring():
    data = parse_body(RecurringFlowCreateSchema)
    flow = recurring_service.create_flow(current_user().company_id, data.model_dump())
    return jsonify({"flow": flow.to_dict()}), 201


@bp.patch("/recurring-flows/<uuid:flow_id>")
@auth_required(*WRITERS)
def update_recurring(flow_id):
    flow = recurring_service.get_flow_or_404(current_user().company_id, flow_id)
    data = parse_body(RecurringFlowUpdateSchema)
    flow = recurring_service.update_flow(flow, data.model_dump(exclude_unset=True))
    return jsonify({"flow": flow.to_dict()})


@bp.delete("/recurring-flows/<uuid:flow_id>")
@auth_required(*WRITERS)
def delete_recurring(flow_id):
    recurring_service.delete_flow(recurring_service.get_flow_or_404(current_user().company_id, flow_id))
    return "", 204


# --------------------------------------------------------------------------- règlements de factures
@bp.get("/invoices/<uuid:invoice_id>")
@auth_required()
def get_invoice(invoice_id):
    invoice = payment_service.get_invoice_or_404(current_user().company_id, invoice_id)
    return jsonify({"invoice": invoice.to_dict(), "payments": [p.to_dict() for p in invoice.payments]})


@bp.post("/invoices/<uuid:invoice_id>/payments")
@auth_required(*WRITERS)
def add_payment(invoice_id):
    actor = current_user()
    invoice = payment_service.get_invoice_or_404(actor.company_id, invoice_id, lock=True)
    data = parse_body(PaymentCreateSchema)
    payment = payment_service.add_payment(actor, invoice, data)
    return jsonify({"payment": payment.to_dict(), "invoice": invoice.to_dict()}), 201


@bp.delete("/invoices/<uuid:invoice_id>/payments/<uuid:payment_id>")
@auth_required(*WRITERS)
def cancel_payment(invoice_id, payment_id):
    invoice = payment_service.get_invoice_or_404(current_user().company_id, invoice_id, lock=True)
    payment_service.cancel_payment(invoice, payment_id)
    return jsonify({"invoice": invoice.to_dict()})


# --------------------------------------------------------------------------- rapprochement
@bp.get("/treasury/reconciliation/suggestions")
@auth_required()
def reconciliation_suggestions():
    items = reconciliation_service.suggestions(current_user().company)
    return jsonify({"items": items, "count": len(items)})


@bp.post("/treasury/reconciliation/apply")
@auth_required(*WRITERS)
def reconciliation_apply():
    actor = current_user()
    data = parse_body(ApplyMatchesSchema)
    results = reconciliation_service.apply_matches(actor, actor.company_id, data.matches)
    return jsonify({"applied": [
        {"payment": payment.to_dict(), "invoice": invoice.to_dict()} for payment, invoice in results
    ]})