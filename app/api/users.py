from flask import Blueprint, jsonify, request

from app.models import Role
from app.schemas.user import UserCreateSchema, UserUpdateSchema
from app.services import user_service
from app.utils.security import auth_required, current_user
from app.utils.validation import parse_body

bp = Blueprint("users", __name__, url_prefix="/api/v1/users")


def _parse_bool(value):
    if value is None:
        return None
    return value.lower() in ("1", "true", "yes")


@bp.get("")
@auth_required(Role.ADMIN)
def list_users():
    page = max(request.args.get("page", 1, type=int), 1)
    per_page = min(max(request.args.get("per_page", 20, type=int), 1), 100)
    pagination = user_service.list_users(
        company_id=current_user().company_id,
        page=page,
        per_page=per_page,
        role=request.args.get("role"),
        search=(request.args.get("search") or "").strip() or None,
        is_active=_parse_bool(request.args.get("is_active")),
    )
    return jsonify(
        {
            "items": [u.to_dict() for u in pagination.items],
            "page": pagination.page,
            "per_page": pagination.per_page,
            "total": pagination.total,
            "pages": pagination.pages,
        }
    )


@bp.post("")
@auth_required(Role.ADMIN)
def create_user():
    data = parse_body(UserCreateSchema)
    user = user_service.create_user(current_user().company_id, data)
    return jsonify({"user": user.to_dict()}), 201


@bp.get("/<uuid:user_id>")
@auth_required(Role.ADMIN)
def get_user(user_id):
    user = user_service.get_user_or_404(current_user().company_id, user_id)
    return jsonify({"user": user.to_dict()})


@bp.patch("/<uuid:user_id>")
@auth_required(Role.ADMIN)
def update_user(user_id):
    actor = current_user()
    target = user_service.get_user_or_404(actor.company_id, user_id)
    data = parse_body(UserUpdateSchema)
    user = user_service.update_user(actor, target, data.model_dump(exclude_unset=True))
    return jsonify({"user": user.to_dict()})