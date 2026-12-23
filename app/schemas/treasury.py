import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.models.treasury import FlowDirection, Frequency
from app.schemas.base import PartialUpdateModel, StrictModel

Amount = Annotated[Decimal, Field(gt=0, max_digits=15, decimal_places=3)]
SignedAmount = Annotated[Decimal, Field(max_digits=15, decimal_places=3)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
Category = Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)]
MIN_DATE, MAX_DATE = date(2000, 1, 1), date(2100, 12, 31)


def _check_bounds(value):
    if value is not None and not MIN_DATE <= value <= MAX_DATE:
        raise ValueError("Date hors de la plage autorisée (2000 à 2100).")
    return value


def _blank_to_none(value):
    return (value.strip() or None) if isinstance(value, str) else value


class BalanceSnapshotSchema(StrictModel):
    amount: SignedAmount
    as_of: date | None = None
    note: Note | None = None

    _bounds = field_validator("as_of")(_check_bounds)
    _clean = field_validator("note")(_blank_to_none)


class RecurringFlowCreateSchema(StrictModel):
    label: Label
    direction: FlowDirection
    amount: Amount
    frequency: Frequency
    start_date: date
    end_date: date | None = None
    category: Category | None = None

    _bounds = field_validator("start_date", "end_date")(_check_bounds)
    _clean = field_validator("category")(_blank_to_none)

    @model_validator(mode="after")
    def check_order(self):
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("La date de fin est antérieure à la date de début.")
        return self


class RecurringFlowUpdateSchema(PartialUpdateModel):
    NON_NULLABLE = ("label", "direction", "amount", "frequency", "start_date", "is_active")

    label: Label | None = None
    direction: FlowDirection | None = None
    amount: Amount | None = None
    frequency: Frequency | None = None
    start_date: date | None = None
    end_date: date | None = None
    category: Category | None = None
    is_active: bool | None = None

    _bounds = field_validator("start_date", "end_date")(_check_bounds)
    _clean = field_validator("category")(_blank_to_none)

    @model_validator(mode="after")
    def non_empty(self):
        if not self.model_fields_set:
            raise ValueError("Aucune modification fournie.")
        return self


class PaymentCreateSchema(StrictModel):
    amount: Amount
    paid_on: date | None = None
    transaction_id: uuid.UUID | None = None
    note: Note | None = None

    _bounds = field_validator("paid_on")(_check_bounds)
    _clean = field_validator("note")(_blank_to_none)


class MatchItem(StrictModel):
    transaction_id: uuid.UUID
    invoice_id: uuid.UUID
    amount: Amount | None = None  


class ApplyMatchesSchema(StrictModel):
    matches: list[MatchItem] = Field(min_length=1, max_length=100)