"""Moteur de prévision de trésorerie : fonctions pures (aucune dépendance Flask ni base).

Formule appliquée jour après jour :  Solde_t = Solde_(t-1) + Entrées_t - Sorties_t
Le solde est un solde de FIN de journée.
"""
import uuid
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import date, timedelta
from decimal import Decimal

ZERO = Decimal(0)
HORIZONS = (7, 30, 60, 90)


@dataclass(frozen=True)
class FlowEvent:
    date: date
    amount: Decimal  # signé : + entrée, - sortie
    kind: str        # RECEIVABLE | PAYABLE | RECURRING_IN | RECURRING_OUT
    label: str
    ref_id: str | None = None
    overdue: bool = False


@dataclass(frozen=True)
class Thresholds:
    low: Decimal = ZERO       # seuil d'alerte
    critical: Decimal = ZERO  # seuil critique


@dataclass
class DayEntry:
    date: date
    inflow: Decimal
    outflow: Decimal
    balance: Decimal
    events: list = field(default_factory=list)


def build_timeline(opening: Decimal, today: date, horizon_days: int, events) -> list[DayEntry]:
    """Une entrée par jour comportant un événement, plus le jour 0 et le dernier jour de l'horizon."""
    end = today + timedelta(days=horizon_days)
    by_day: dict[date, list[FlowEvent]] = {}
    for event in events:
        if today <= event.date <= end:
            by_day.setdefault(event.date, []).append(event)

    balance, timeline = opening, []
    for day in sorted(set(by_day) | {today, end}):
        day_events = sorted(by_day.get(day, []), key=lambda e: (e.amount > 0, e.label))  # sorties d'abord
        inflow = sum((e.amount for e in day_events if e.amount > 0), ZERO)
        outflow = sum((-e.amount for e in day_events if e.amount < 0), ZERO)
        balance = balance + inflow - outflow
        timeline.append(DayEntry(day, inflow, outflow, balance, day_events))
    return timeline


def classify(min_balance: Decimal, thresholds: Thresholds) -> str:
    if min_balance < 0:
        return "NEGATIVE"
    if min_balance < thresholds.critical:
        return "CRITICAL"
    if min_balance < thresholds.low:
        return "LOW"
    return "OK"


def summarize(opening: Decimal, timeline: list[DayEntry], today: date,
              horizon_days: int, thresholds: Thresholds) -> dict:
    end = today + timedelta(days=horizon_days)
    window = [entry for entry in timeline if entry.date <= end]
    points = [(today, opening)] + [(entry.date, entry.balance) for entry in window]
    min_date, min_balance = min(points, key=lambda p: (p[1], p[0]))

    def first_below(limit: Decimal):
        return next((day for day, balance in points if balance < limit), None)

    total_in = sum((e.inflow for e in window), ZERO)
    total_out = sum((e.outflow for e in window), ZERO)
    return {
        "horizon_days": horizon_days,
        "end_date": end,
        "opening_balance": opening,
        "closing_balance": window[-1].balance,
        "total_inflow": total_in,
        "total_outflow": total_out,
        "net_flow": total_in - total_out,
        "min_balance": min_balance,
        "min_balance_date": min_date,
        "first_negative_date": first_below(ZERO),
        "first_below_critical_date": first_below(thresholds.critical) if thresholds.critical > 0 else None,
        "first_below_low_date": first_below(thresholds.low) if thresholds.low > 0 else None,
        "status": classify(min_balance, thresholds),
    }


def jsonable(value):
    """Convertit récursivement Decimal (3 décimales, en texte), dates, UUID et dataclasses."""
    if isinstance(value, Decimal):
        return f"{value:.3f}"
    if isinstance(value, date):  
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: jsonable(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value