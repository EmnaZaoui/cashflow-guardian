import uuid
from datetime import date

from flask import Blueprint, jsonify, request

from app.errors import ApiError
from app.models import Role
from app.models.finance import InvoiceDirection, InvoiceStatus, PartyKind, TransactionSource
from app.schemas.validation import PartyUpdateSchema
from app.services import ledger_service
from app.utils.security import auth_required, current_user
from app.utils.validation import parse_body

bp = Blueprint("ledger", __name__, url_prefix="/api/v1")


def _invalid(name, message):
    return ApiError("Paramètre invalide.", 422, "validation_error", [{"field": name, "message": message}])


def _page():
    page = max(request.args.get("page", 1, type=int), 1)
    per_page = min(max(request.args.get("per_page", 20, type=int), 1), 100)
    return page, per_page


def _enum_arg(name, enum_cls):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return enum_cls(value.upper()).value
    except ValueError:
        raise _invalid(name, "Valeurs possibles : " + ", ".join(e.value for e in enum_cls))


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


def _paged(pagination):
    return jsonify({
        "items": [item.to_dict() for item in pagination.items],
        "page": pagination.page, "per_page": pagination.per_page,
        "total": pagination.total, "pages": pagination.pages,
    })


@bp.get("/parties")
@auth_required()
def list_parties():
    page, per_page = _page()
    return _paged(ledger_service.list_parties(
        current_user().company_id, page, per_page,
        kind=_enum_arg("kind", PartyKind),
        search=(request.args.get("search") or "").strip() or None,
    ))


@bp.patch("/parties/<uuid:party_id>")
@auth_required(Role.ADMIN, Role.FINANCIAL_MANAGER)
def update_party(party_id):
    data = parse_body(PartyUpdateSchema)
    party = ledger_service.update_party(
        current_user().company_id, party_id, data.model_dump(exclude_unset=True))
    return jsonify({"party": party.to_dict()})


@bp.get("/invoices")
@auth_required()
def list_invoices():
    page, per_page = _page()
    return _paged(ledger_service.list_invoices(
        current_user().company_id, page, per_page,
        direction=_enum_arg("direction", InvoiceDirection),
        status=_enum_arg("status", InvoiceStatus),
        party_id=_uuid_arg("party_id"),
        due_before=_date_arg("due_before"),
        due_after=_date_arg("due_after"),
        overdue=request.args.get("overdue", "").lower() in ("1", "true", "yes"),
    ))


@bp.get("/transactions")
@auth_required()
def list_transactions():
    page, per_page = _page()
    return _paged(ledger_service.list_transactions(
        current_user().company_id, page, per_page,
        source=_enum_arg("source", TransactionSource),
        date_from=_date_arg("date_from"),
        date_to=_date_arg("date_to"),
    ))