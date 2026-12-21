from flask import Blueprint, jsonify

from app.models import Role
from app.schemas.company import CompanyUpdateSchema, SettingsUpdateSchema
from app.services import company_service
from app.utils.security import auth_required, current_user
from app.utils.validation import parse_body

bp = Blueprint("company", __name__, url_prefix="/api/v1/company")


@bp.get("")
@auth_required()
def get_company():
    company = current_user().company
    return jsonify({"company": company.to_dict(), "settings": company.settings.to_dict()})


@bp.patch("")
@auth_required(Role.ADMIN)
def update_company():
    data = parse_body(CompanyUpdateSchema)
    company = company_service.update_company(
        current_user().company, data.model_dump(exclude_unset=True)
    )
    return jsonify({"company": company.to_dict()})


@bp.get("/settings")
@auth_required()
def get_settings():
    return jsonify({"settings": current_user().company.settings.to_dict()})


@bp.patch("/settings")
@auth_required(Role.ADMIN, Role.FINANCIAL_MANAGER)
def update_settings():
    data = parse_body(SettingsUpdateSchema)
    settings = company_service.update_settings(
        current_user().company, data.model_dump(exclude_unset=True)
    )
    return jsonify({"settings": settings.to_dict()})