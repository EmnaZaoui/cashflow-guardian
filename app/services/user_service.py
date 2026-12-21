from app.errors import ApiError
from app.extensions import db
from app.models import User
from app.utils.db import commit_or_conflict


def list_users(company_id, page: int, per_page: int, role=None, search=None, is_active=None):
    # company_id vient TOUJOURS de l'utilisateur authentifié : isolation des données
    stmt = db.select(User).where(User.company_id == company_id)
    if role:
        stmt = stmt.where(User.role == role)
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)
    if search:
        pattern = f"%{search}%"
        stmt = stmt.where(
            db.or_(
                User.email.ilike(pattern),
                User.first_name.ilike(pattern),
                User.last_name.ilike(pattern),
            )
        )
    stmt = stmt.order_by(User.created_at.desc())
    return db.paginate(stmt, page=page, per_page=per_page, max_per_page=100, error_out=False)


def get_user_or_404(company_id, user_id) -> User:
    user = db.session.scalar(
        db.select(User).where(User.id == user_id, User.company_id == company_id)
    )
    if user is None:
        # 404 (et non 403) : on ne révèle pas l'existence d'un utilisateur d'une autre entreprise
        raise ApiError("Utilisateur introuvable.", 404, "not_found")
    return user


def create_user(company_id, data) -> User:
    if db.session.scalar(db.select(User.id).where(User.email == data.email)):
        raise ApiError("Un compte existe déjà avec cet email.", 409, "email_already_used")
    user = User(
        company_id=company_id,
        email=data.email,
        first_name=data.first_name,
        last_name=data.last_name,
        role=data.role,
    )
    user.set_password(data.password)
    db.session.add(user)
    commit_or_conflict("Un compte existe déjà avec cet email.")
    return user


def update_user(actor: User, target: User, data: dict) -> User:
    if target.id == actor.id:
        if data.get("is_active") is False:
            raise ApiError("Vous ne pouvez pas désactiver votre propre compte.", 400, "self_deactivation")
        if "role" in data and data["role"] != target.role:
            raise ApiError("Vous ne pouvez pas modifier votre propre rôle.", 400, "self_role_change")

    for field, value in data.items():
        setattr(target, field, value)
    commit_or_conflict()
    return target