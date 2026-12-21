import uuid
from functools import wraps

from flask import g
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request

from app.errors import ApiError
from app.extensions import db
from app.models.user import Role, User


def load_active_user(identity) -> User:
    """Recharge l'utilisateur depuis la base à chaque requête : un compte désactivé
    ou un rôle modifié est pris en compte immédiatement, sans attendre l'expiration du token."""
    try:
        user_id = uuid.UUID(str(identity))
    except ValueError:
        raise ApiError("Token invalide.", 401, "invalid_token")

    user = db.session.get(User, user_id)
    if user is None or not user.is_active or not user.company.is_active:
        raise ApiError("Compte introuvable ou désactivé.", 401, "unauthorized")
    return user


def auth_required(*roles: Role):
    """Exige un access token valide et, si précisé, l'un des rôles donnés."""
    allowed = {r.value for r in roles}

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            verify_jwt_in_request()
            user = load_active_user(get_jwt_identity())
            if allowed and user.role not in allowed:
                raise ApiError("Accès refusé : droits insuffisants.", 403, "forbidden")
            g.current_user = user
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def current_user() -> User:
    return g.current_user