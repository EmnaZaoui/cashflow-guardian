"""Calendrier des flux récurrents (fonctions pures)."""
import calendar
from datetime import date, timedelta

_STEPS = {"MONTHLY": 1, "QUARTERLY": 3, "YEARLY": 12}


def add_months(anchor: date, months: int) -> date:
    """Ajoute des mois en gardant le jour d'ancrage (31 janvier + 1 mois = 28 février)."""
    year_offset, month0 = divmod(anchor.month - 1 + months, 12)
    year = anchor.year + year_offset
    day = min(anchor.day, calendar.monthrange(year, month0 + 1)[1])
    return date(year, month0 + 1, day)


def occurrences(frequency: str, start: date, end: date | None,
                window_start: date, window_end: date) -> list[date]:
    """Dates d'occurrence comprises dans [window_start, window_end] (bornes incluses)."""
    last = min(window_end, end) if end else window_end
    if last < start or last < window_start:
        return []

    if frequency == "WEEKLY":
        if window_start <= start:
            current = start
        else:
            weeks = -(-(window_start - start).days // 7)  # arrondi supérieur
            current = start + timedelta(days=7 * weeks)
        found = []
        while current <= last:
            found.append(current)
            current += timedelta(days=7)
        return found

    step = _STEPS[frequency]
    found, k = [], 0
    while True:
        current = add_months(start, k * step)
        if current > last:
            return found
        if current >= window_start:
            found.append(current)
        k += 1