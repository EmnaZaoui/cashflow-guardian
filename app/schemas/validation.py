import math
import uuid
from typing import Annotated, Any

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.models.document import DocumentType
from app.schemas.base import PartialUpdateModel, StrictModel

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


def _finite(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Valeur numérique non finie.")
    if isinstance(value, dict):
        for item in value.values():
            _finite(item)
    elif isinstance(value, list):
        for item in value:
            _finite(item)


class ValidateSchema(StrictModel):
    confirm_warnings: bool = False


class ExtractedDataUpdateSchema(StrictModel):
    """Correction manuelle : `fields` est fusionné avec les données extraites, puis revalidé
    par le schéma du type de document (champs inconnus refusés)."""

    document_type: DocumentType | None = None
    fields: dict[str, Any] = Field(default_factory=dict)

    @field_validator("fields")
    @classmethod
    def finite_numbers(cls, value):
        _finite(value)
        return value

    @model_validator(mode="after")
    def not_empty(self):
        if not self.fields and self.document_type is None:
            raise ValueError("Aucune correction fournie.")
        return self


class DuplicateSchema(StrictModel):
    duplicate_of_id: uuid.UUID | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None


class ReopenSchema(StrictModel):
    reason: Reason


class PartyUpdateSchema(PartialUpdateModel):
    NON_NULLABLE = ("name",)

    name: str | None = Field(default=None, min_length=2, max_length=150)
    tax_id: str | None = Field(default=None, max_length=50)

    @field_validator("name", "tax_id")
    @classmethod
    def clean(cls, value):
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def non_empty(self):
        if not self.model_fields_set:
            raise ValueError("Aucune modification fournie.")
        return self