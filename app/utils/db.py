from sqlalchemy.exc import IntegrityError

from app.errors import ApiError
from app.extensions import db


def commit_or_conflict(message: str = "Cette ressource existe déjà.") -> None:
    """Commit, et transforme une violation d'unicité en erreur 409 propre."""
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ApiError(message, 409, "conflict")