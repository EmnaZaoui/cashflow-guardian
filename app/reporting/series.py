"""Séries et agrégats du dashboard : fonctions pures (aucune dépendance Flask ni base de données)."""
from datetime import date, timedelta
from decimal import Decimal

from app.treasury.recurrence import add_months

ZERO = Decimal(0)
UNCATEGORIZED = "Non catégorisé"


def granularity(date_from: date, date_to: date) -> str:
    days = (date_to - date_from).days + 1
    return "day" if days <= 31 else "week" if days <= 120 else "month"


def bucket_start(day: date, gran: str) -> date:
    if gran == "day":
        return day
    if gran == "week":
        return day - timedelta(days=day.weekday())  # lundi
    return day.replace(day=1)


def _next(day: date, gran: str) -> date:
    if gran == "day":
        return day + timedelta(days=1)
    return day + timedelta(days=7) if gran == "week" else add_months(day, 1)


def flow_series(rows, date_from: date, date_to: date, gran: str) -> list[dict]:
    """rows : (date, montant signé, catégorie). Renvoie toutes les périodes, même vides."""
    buckets: dict[date, list] = {}
    current = bucket_start(date_from, gran)
    while current <= date_to:
        buckets[current] = [ZERO, ZERO]
        current = _next(current, gran)
    for day, amount, _ in rows:
        bucket = buckets.get(bucket_start(day, gran)) if date_from <= day <= date_to else None
        if bucket is None:
            continue
        if amount > 0:
            bucket[0] += amount
        else:
            bucket[1] += -amount
    return [{"period": k, "inflow": v[0], "outflow": v[1], "net": v[0] - v[1]}
            for k, v in sorted(buckets.items())]


def totals(rows) -> dict:
    inflow = sum((a for _, a, _ in rows if a > 0), ZERO)
    outflow = sum((-a for _, a, _ in rows if a < 0), ZERO)
    return {"inflow": inflow, "outflow": outflow, "net": inflow - outflow, "count": len(rows)}


def category_breakdown(rows, limit: int = 8) -> list[dict]:
    sums: dict[str, Decimal] = {}
    for _, amount, category in rows:
        if amount < 0:
            label = category or UNCATEGORIZED
            sums[label] = sums.get(label, ZERO) + (-amount)
    grand = sum(sums.values(), ZERO)
    if grand <= 0:
        return []
    ranked = sorted(sums.items(), key=lambda kv: kv[1], reverse=True)

    def entry(label, value):
        return {"category": label, "amount": value, "share_pct": (value / grand * 100).quantize(Decimal("0.1"))}

    out = [entry(label, value) for label, value in ranked[:limit]]
    rest = sum((v for _, v in ranked[limit:]), ZERO)
    if rest > 0:
        out.append(entry("Autres", rest))
    return out


def change_pct(current: Decimal, previous: Decimal):
    if previous == 0:
        return None
    return ((current - previous) / previous * 100).quantize(Decimal("0.1"))