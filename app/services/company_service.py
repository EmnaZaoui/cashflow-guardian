from decimal import Decimal

from app.errors import ApiError
from app.models import Company
from app.utils.db import commit_or_conflict


def update_company(company: Company, data: dict) -> Company:
    for field, value in data.items():
        setattr(company, field, value)
    commit_or_conflict("Ce matricule fiscal est déjà utilisé.")
    return company


def update_settings(company: Company, data: dict):
    settings = company.settings

    low = Decimal(str(data.get("low_balance_threshold", settings.low_balance_threshold)))
    critical = Decimal(str(data.get("critical_balance_threshold", settings.critical_balance_threshold)))
    if critical > low:
        raise ApiError(
            "Le seuil critique doit être inférieur ou égal au seuil d'alerte.",
            422,
            "invalid_thresholds",
        )

    for field, value in data.items():
        setattr(settings, field, value)
    commit_or_conflict()
    return settings