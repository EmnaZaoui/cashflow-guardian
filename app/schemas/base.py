import re
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator


class StrictModel(BaseModel):
    """Refuse tout champ inconnu (protection contre l'injection de champs)."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)


class PartialUpdateModel(StrictModel):
    """Schéma de mise à jour partielle : certains champs ne peuvent pas être null."""

    NON_NULLABLE: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="after")
    def _forbid_null(self):
        for field in self.NON_NULLABLE:
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Le champ '{field}' ne peut pas être null.")
        return self


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


def validate_password_strength(value: str) -> str:
    if not 8 <= len(value) <= 128:
        raise ValueError("Le mot de passe doit contenir entre 8 et 128 caractères.")
    if not re.search(r"[a-z]", value):
        raise ValueError("Le mot de passe doit contenir une minuscule.")
    if not re.search(r"[A-Z]", value):
        raise ValueError("Le mot de passe doit contenir une majuscule.")
    if not re.search(r"\d", value):
        raise ValueError("Le mot de passe doit contenir un chiffre.")
    return value