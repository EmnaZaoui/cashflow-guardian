from datetime import datetime, timezone

from flask_jwt_extended import create_access_token, create_refresh_token
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app.errors import ApiError
from app.extensions import db
from app.models import Company, CompanySettings, Role, User
from app.models.user import PASSWORD_HASH_METHOD
from app.utils.db import commit_or_conflict

# Utilisé pour garder un temps de réponse constant quand l'email n'existe pas
_DUMMY_HASH = generate_password_hash("not-a-real-password", method=PASSWORD_HASH_METHOD)


def _issue_tokens(user: User) -> dict:
    identity = str(user.id)
    return {
        "access_token": create_access_token(identity=identity),
        "refresh_token": create_refresh_token(identity=identity),
    }


def register(data) -> dict:
    if db.session.scalar(db.select(User.id).where(User.email == data.email)):
        raise ApiError("Un compte existe déjà avec cet email.", 409, "email_already_used")

    company = Company(name=data.company_name, tax_id=data.tax_id)
    company.settings = CompanySettings()
    user = User(
        company=company,
        email=data.email,
        first_name=data.first_name,
        last_name=data.last_name,
        role=Role.ADMIN.value,
    )
    user.set_password(data.password)

    db.session.add_all([company, user])
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ApiError("Email ou matricule fiscal déjà utilisé.", 409, "conflict")

    return {"user": user.to_dict(), "company": company.to_dict(), **_issue_tokens(user)}


def login(email: str, password: str) -> dict:
    user = db.session.scalar(db.select(User).where(User.email == email))
    if user is None:
        check_password_hash(_DUMMY_HASH, password)
        raise ApiError("Email ou mot de passe incorrect.", 401, "invalid_credentials")
    if not user.check_password(password):
        raise ApiError("Email ou mot de passe incorrect.", 401, "invalid_credentials")
    if not user.is_active or not user.company.is_active:
        raise ApiError("Ce compte est désactivé.", 403, "account_disabled")

    user.last_login_at = datetime.now(timezone.utc)
    db.session.commit()
    return {"user": user.to_dict(), "company": user.company.to_dict(), **_issue_tokens(user)}


def change_password(user: User, current_password: str, new_password: str) -> None:
    if not user.check_password(current_password):
        raise ApiError("Mot de passe actuel incorrect.", 400, "invalid_current_password")
    if current_password == new_password:
        raise ApiError("Le nouveau mot de passe doit être différent.", 400, "same_password")
    user.set_password(new_password)
    commit_or_conflict()