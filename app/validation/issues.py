from dataclasses import dataclass
from enum import Enum


class Severity(str, Enum):
    ERROR = "ERROR"      # bloque la validation
    WARNING = "WARNING"  # exige une confirmation explicite de l'utilisateur
    INFO = "INFO"        # simple information


@dataclass(frozen=True)
class Issue:
    code: str
    severity: Severity
    message: str
    field: str | None = None
    meta: dict | None = None

    def to_dict(self) -> dict:
        data = {"code": self.code, "severity": self.severity.value, "message": self.message}
        if self.field:
            data["field"] = self.field
        if self.meta:
            data["meta"] = self.meta
        return data


@dataclass
class Report:
    issues: list[Issue]

    def _of(self, severity: Severity) -> list[Issue]:
        return [i for i in self.issues if i.severity == severity]

    @property
    def errors(self) -> list[Issue]:
        return self._of(Severity.ERROR)

    @property
    def warnings(self) -> list[Issue]:
        return self._of(Severity.WARNING)

    @property
    def can_validate(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {
            "can_validate": self.can_validate,
            "requires_confirmation": bool(self.warnings),
            "counts": {
                "errors": len(self.errors),
                "warnings": len(self.warnings),
                "infos": len(self._of(Severity.INFO)),
            },
            "issues": [i.to_dict() for i in self.issues],
        }