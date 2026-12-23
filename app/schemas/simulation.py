import uuid
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.schemas.base import StrictModel

Amount = Annotated[Decimal, Field(gt=0, max_digits=15, decimal_places=3)]
Percent = Annotated[Decimal, Field(gt=0, le=500, max_digits=6, decimal_places=2)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
SimName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=150)]
MIN_DATE, MAX_DATE = date(2000, 1, 1), date(2100, 12, 31)


class ActionType(str, Enum):
    CUSTOMER_DELAY = "CUSTOMER_DELAY"
    SUPPLIER_DELAY = "SUPPLIER_DELAY"
    PAY_INVOICE_NOW = "PAY_INVOICE_NOW"
    COLLECT_INVOICE = "COLLECT_INVOICE"
    EXPENSE_INCREASE = "EXPENSE_INCREASE"
    EXCEPTIONAL_EXPENSE = "EXCEPTIONAL_EXPENSE"
    EXCEPTIONAL_INCOME = "EXCEPTIONAL_INCOME"
    DEFER_RECURRING_FLOW = "DEFER_RECURRING_FLOW"


_REQUIRED = {
    "CUSTOMER_DELAY": ("delay_days",),
    "SUPPLIER_DELAY": ("delay_days",),
    "PAY_INVOICE_NOW": ("invoice_id",),
    "COLLECT_INVOICE": ("invoice_id",),
    "EXPENSE_INCREASE": ("percent",),
    "EXCEPTIONAL_EXPENSE": ("amount",),
    "EXCEPTIONAL_INCOME": ("amount",),
    "DEFER_RECURRING_FLOW": ("flow_id", "delay_days"),
}


class ActionSchema(StrictModel):
    type: ActionType
    party_id: uuid.UUID | None = None
    invoice_id: uuid.UUID | None = None
    flow_id: uuid.UUID | None = None
    amount: Amount | None = None
    delay_days: int | None = Field(default=None, ge=1, le=365)
    percent: Percent | None = None
    on_date: date | None = None
    scope: Literal["RECURRING", "ALL"] = "RECURRING"
    first_only: bool = False
    label: Label | None = None

    @field_validator("on_date")
    @classmethod
    def date_bounds(cls, value):
        if value is not None and not MIN_DATE <= value <= MAX_DATE:
            raise ValueError("Date hors de la plage autorisée (2000 à 2100).")
        return value

    @model_validator(mode="after")
    def check_params(self):
        kind = self.type
        missing = [name for name in _REQUIRED[kind] if getattr(self, name) is None]
        if missing:
            raise ValueError(f"Paramètre(s) requis pour {kind} : {', '.join(missing)}.")
        if kind == "SUPPLIER_DELAY":
            if not (self.party_id or self.invoice_id):
                raise ValueError("Précise party_id (fournisseur) ou invoice_id.")
            if self.amount is not None and not self.invoice_id:
                raise ValueError("amount n'est utilisable qu'avec invoice_id (report partiel).")
        return self


class SimulationSchema(StrictModel):
    name: SimName | None = None
    horizon: Literal[7, 30, 60, 90] | None = None
    # hypothèses communes à l'avant ET à l'après
    receivable_delay_days: int = Field(default=0, ge=0, le=365)
    payable_delay_days: int = Field(default=0, ge=0, le=365)
    include_overdue_receivables: bool = False
    include_recurring: bool = True
    actions: list[ActionSchema] = Field(min_length=1, max_length=10)
    save: bool = False


SCENARIO_CATALOG = [
    {"type": "CUSTOMER_DELAY", "label": "Un client paie avec du retard",
     "required": ["delay_days"], "optional": ["party_id", "invoice_id"],
     "description": "Décale les encaissements d'un client. Sans party_id ni invoice_id, le client "
                    "principal (plus grosses créances ouvertes) est retenu."},
    {"type": "PAY_INVOICE_NOW", "label": "Une facture fournisseur est payée immédiatement",
     "required": ["invoice_id"], "optional": ["amount"],
     "description": "Avance le paiement d'une dette à aujourd'hui (total ou partiel)."},
    {"type": "COLLECT_INVOICE", "label": "Un client règle une facture (éventuellement en retard)",
     "required": ["invoice_id"], "optional": ["amount", "on_date"],
     "description": "Place l'encaissement à on_date (aujourd'hui par défaut). Réintègre une créance échue."},
    {"type": "EXPENSE_INCREASE", "label": "Les dépenses augmentent",
     "required": ["percent"], "optional": ["scope"],
     "description": "Hausse en % des dépenses récurrentes (scope=RECURRING) ou de toutes les sorties (ALL)."},
    {"type": "EXCEPTIONAL_EXPENSE", "label": "Une dépense exceptionnelle apparaît",
     "required": ["amount"], "optional": ["on_date", "label"],
     "description": "Ajoute une sortie ponctuelle."},
    {"type": "EXCEPTIONAL_INCOME", "label": "Une entrée exceptionnelle apparaît",
     "required": ["amount"], "optional": ["on_date", "label"],
     "description": "Ajoute une entrée ponctuelle."},
    {"type": "SUPPLIER_DELAY", "label": "Un délai de paiement fournisseur est négocié",
     "required": ["delay_days", "party_id ou invoice_id"], "optional": ["amount (avec invoice_id)"],
     "description": "Repousse les paiements d'un fournisseur ou d'une facture (report partiel possible)."},
    {"type": "DEFER_RECURRING_FLOW", "label": "Une dépense récurrente est reportée",
     "required": ["flow_id", "delay_days"], "optional": ["first_only"],
     "description": "Décale les occurrences d'un flux récurrent (ou seulement la prochaine)."},
]