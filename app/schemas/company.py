from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.base import PartialUpdateModel


def _clean(value):
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


class CompanyUpdateSchema(PartialUpdateModel):
    NON_NULLABLE = ("name",)

    name: str | None = Field(default=None, min_length=2, max_length=150)
    legal_name: str | None = Field(default=None, max_length=200)
    tax_id: str | None = Field(default=None, max_length=50)
    address: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=30)

    @field_validator("name", "legal_name", "tax_id", "address", "phone")
    @classmethod
    def clean_text(cls, v):
        return _clean(v)


class SettingsUpdateSchema(PartialUpdateModel):
    NON_NULLABLE = (
        "currency",
        "low_balance_threshold",
        "critical_balance_threshold",
        "forecast_horizon_days",
        "overdue_alert_days",
    )

    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    low_balance_threshold: Decimal | None = Field(default=None, ge=0, le=Decimal("999999999999"))
    critical_balance_threshold: Decimal | None = Field(
        default=None, ge=0, le=Decimal("999999999999")
    )
    forecast_horizon_days: Literal[7, 30, 60, 90] | None = None
    overdue_alert_days: int | None = Field(default=None, ge=0, le=90)

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, v):
        return v.upper() if v else v

    @model_validator(mode="after")
    def non_empty(self):
        if not self.model_fields_set:
            raise ValueError("Aucun paramètre fourni.")
        return self