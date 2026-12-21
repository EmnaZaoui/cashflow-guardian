from typing import Annotated

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.models.document import DocumentType
from app.schemas.base import PartialUpdateModel, StrictModel


class UploadParamsSchema(StrictModel):
    document_type: DocumentType = Field(default=DocumentType.UNKNOWN, validate_default=True)


class DocumentUpdateSchema(PartialUpdateModel):
    NON_NULLABLE = ("document_type",)

    document_type: DocumentType | None = None
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("notes")
    @classmethod
    def clean_notes(cls, v):
        if isinstance(v, str):
            return v.strip() or None
        return v

    @model_validator(mode="after")
    def non_empty(self):
        if not self.model_fields_set:
            raise ValueError("Aucune modification fournie.")
        return self


class RejectSchema(StrictModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]