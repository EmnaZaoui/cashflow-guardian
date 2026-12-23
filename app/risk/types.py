"""Types du moteur de risques (aucune dépendance Flask ni base de données)."""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.treasury.engine import Thresholds

HIGH, MEDIUM, LOW = "HIGH", "MEDIUM", "LOW"
RANK = {HIGH: 3, MEDIUM: 2, LOW: 1}


@dataclass(frozen=True)
class RiskSettings:
    """Seuils des règles. Les seuils de solde (alerte / critique) viennent des paramètres de l'entreprise."""

    stress_delay_days: int = 15            # retard de paiement simulé dans le scénario de stress
    overdue_medium_days: int = 30
    overdue_high_days: int = 60
    late_min_invoices: int = 3             # factures soldées minimum pour estimer le retard d'un client
    late_low_days: int = 7
    late_medium_days: int = 15
    late_high_days: int = 30
    concentration_medium: Decimal = Decimal("0.40")
    concentration_high: Decimal = Decimal("0.60")
    cluster_window_days: int = 7
    cluster_medium: Decimal = Decimal("0.50")   # part du solde
    cluster_high: Decimal = Decimal("1.00")
    expense_window_days: int = 30
    expense_min_windows: int = 3
    expense_ratio_medium: Decimal = Decimal("1.5")
    expense_ratio_high: Decimal = Decimal("2.0")
    expense_min_increase: Decimal = Decimal("500")
    decline_min_weeks: int = 4
    decline_min_streak: int = 3
    runway_high_days: int = 30
    runway_medium_days: int = 90
    deviation_medium: Decimal = Decimal("0.20")
    deviation_high: Decimal = Decimal("0.40")
    deviation_min_amount: Decimal = Decimal("200")
    max_evidence: int = 8

    @classmethod
    def from_mapping(cls, cfg) -> "RiskSettings":
        d = cls()

        def number(key, fallback, kind=Decimal):
            return kind(str(cfg.get(key, fallback)))

        return cls(
            stress_delay_days=number("RISK_STRESS_DELAY_DAYS", d.stress_delay_days, int),
            concentration_medium=number("RISK_CONCENTRATION_MEDIUM", d.concentration_medium),
            concentration_high=number("RISK_CONCENTRATION_HIGH", d.concentration_high),
            cluster_window_days=number("RISK_CLUSTER_WINDOW_DAYS", d.cluster_window_days, int),
            expense_ratio_medium=number("RISK_EXPENSE_RATIO_MEDIUM", d.expense_ratio_medium),
            expense_ratio_high=number("RISK_EXPENSE_RATIO_HIGH", d.expense_ratio_high),
            expense_min_increase=number("RISK_EXPENSE_MIN_INCREASE", d.expense_min_increase),
            deviation_medium=number("RISK_DEVIATION_MEDIUM", d.deviation_medium),
            deviation_high=number("RISK_DEVIATION_HIGH", d.deviation_high),
        )


@dataclass(frozen=True)
class Risk:
    type: str
    severity: str
    title: str
    message: str
    rule: str                 # règle déclenchée (explicabilité)
    fingerprint: str          # identité stable du risque d'une analyse à l'autre
    metrics: dict = field(default_factory=dict)
    evidence: list = field(default_factory=list)


@dataclass(frozen=True)
class CustomerHistory:
    party_key: str
    party_name: str
    delays: tuple             # jours de retard de chaque facture soldée (négatif = payée en avance)


@dataclass
class RiskInput:
    today: date
    currency: str
    horizon_days: int
    balance: Decimal
    balance_known: bool
    thresholds: Thresholds
    overdue_alert_days: int
    invoices: list            # factures ouvertes (cf. forecast_service.OpenInvoice)
    timeline: list            # prévision de base (DayEntry)
    base: dict                # summarize(...) du scénario de base
    stress: dict | None       # summarize(...) si tous les clients paient en retard
    stress_delay_days: int
    histories: list = field(default_factory=list)
    tx_rows: list = field(default_factory=list)   # (date, montant signé, catégorie), mouvements réels
    first_tx_date: date | None = None
    deviation: dict | None = None