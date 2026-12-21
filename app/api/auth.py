from flask import Blueprint, jsonify
from flask_jwt_extended import create_access_token, get_jwt_identity, verify_jwt_in_request

from app.extensions import limiter
from app.schemas.auth import ChangePasswordSchema, LoginSchema, RegisterSchema
from app.services import auth_service
from app.utils.security import auth_required, current_user, load_active_user
from app.utils.validation import parse_body

bp = Blueprint("auth", __name__, url_prefix="/api/v1/auth")


@bp.post("/register")
@limiter.limit("5 per minute")
def register():
    data = parse_body(RegisterSchema)
    return jsonify(auth_service.register(data)), 201


@bp.post("/login")
@limiter.limit("10 per minute")
def login():
    data = parse_body(LoginSchema)
    return jsonify(auth_service.login(data.email, data.password))


@bp.post("/refresh")
def refresh():
    verify_jwt_in_request(refresh=True)
    user = load_active_user(get_jwt_identity())
    return jsonify({"access_token": create_access_token(identity=str(user.id))})


@bp.get("/me")
@auth_required()
def me():
    user = current_user()
    return jsonify({"user": user.to_dict(), "company": user.company.to_dict()})


@bp.post("/change-password")
@auth_required()
def change_password():
    data = parse_body(ChangePasswordSchema)
    auth_service.change_password(current_user(), data.current_password, data.new_password)
    return jsonify({"message": "Mot de passe modifié avec succès."})