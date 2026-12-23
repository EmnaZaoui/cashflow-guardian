"""Détecteurs de risques : fonctions pures (aucune dépendance Flask ni base de données).

Chaque détecteur reçoit un RiskInput et renvoie des Risk. La gravité vient toujours de règles
explicites ou de statistiques simples, jamais d'un LLM.
"""
import math
import statistics
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.risk.types import HIGH, LOW, MEDIUM, RANK, Risk, RiskInput, RiskSettings

ZERO = Decimal(0)
HUNDRED = Decimal(100)
WEIGHTS = {HIGH: 30, MEDIUM: 12, LOW: 4}
RECEIVABLE, PAYABLE = "RECEIVABLE", "PAYABLE"
UNCATEGORIZED = "Non catégorisé"


# --------------------------------------------------------------------------- helpers
def money(value) -> str:
    return f"{Decimal(value):,.3f}".replace(",", " ").replace(".", ",")


def fmt_date(value) -> str:
    return f"{value:%d/%m/%Y}"


def _pct(ratio: Decimal) -> Decimal:
    return (ratio * HUNDRED).quantize(Decimal("0.1"), ROUND_HALF_UP)


def _invoice_evidence(invoices, limit):
    ranked = sorted(invoices, key=lambda i: i.remaining, reverse=True)[:limit]
    return [{"kind": "invoice", "id": i.id, "number": i.number, "party": i.party_name,
             "due_date": i.due_date, "amount": i.remaining} for i in ranked]


def _outflows(timeline, until, limit):
    events = [ev for entry in timeline if entry.date <= until for ev in entry.events if ev.amount < 0]
    events.sort(key=lambda ev: ev.amount)  # les plus grosses sorties d'abord
    return [{"kind": "outflow", "label": ev.label, "date": ev.date, "amount": -ev.amount,
             "flow": ev.kind, "ref_id": ev.ref_id} for ev in events[:limit]]


def balance_on(timeline, opening: Decimal, day) -> Decimal:
    """Solde prévu en fin de journée `day` (dernière entrée de la prévision antérieure ou égale)."""
    value = opening
    for entry in timeline:
        if entry.date <= day:
            value = entry.balance
        else:
            break
    return value


def _overdue(inp: RiskInput, direction: str):
    limit = inp.today - timedelta(days=inp.overdue_alert_days)
    return [i for i in inp.invoices if i.direction == direction and i.due_date < limit]


# --------------------------------------------------------------------------- 1. liquidité
def detect_liquidity(inp: RiskInput, s: RiskSettings) -> list[Risk]:
    if not inp.balance_known:
        return []  # sans solde connu, ces règles donneraient de fausses alertes
    base, cur, out = inp.base, inp.currency, []
    min_balance = base["min_balance"]

    if min_balance < 0:
        first_neg = base["first_negative_date"]
        required = sum((e.outflow for e in inp.timeline if e.date <= first_neg), ZERO)
        gap = -min_balance
        out.append(Risk(
            type="LIQUIDITY_SHORTAGE", severity=HIGH, fingerprint="LIQUIDITY_SHORTAGE",
            title="Risque de solde négatif",
            message=(f"Le solde prévisionnel devient négatif le {fmt_date(first_neg)} et atteint "
                     f"{money(min_balance)} {cur} le {fmt_date(base['min_balance_date'])} : il manque "
                     f"{money(gap)} {cur} pour honorer {money(required)} {cur} de paiements."),
            rule="Solde prévisionnel minimum < 0 sur l'horizon de prévision.",
            metrics={
                "predicted_balance": min_balance, "min_balance_date": base["min_balance_date"],
                "first_negative_date": first_neg, "days_until_negative": (first_neg - inp.today).days,
                "required_payments": required, "risk_gap": gap,
                "opening_balance": base["opening_balance"], "horizon_days": inp.horizon_days,
            },
            evidence=_outflows(inp.timeline, first_neg, s.max_evidence),
        ))
    elif base["status"] in ("CRITICAL", "LOW"):
        critical = base["status"] == "CRITICAL"
        threshold = inp.thresholds.critical if critical else inp.thresholds.low
        label = "critique" if critical else "d'alerte"
        out.append(Risk(
            type="BALANCE_BELOW_THRESHOLD", severity=HIGH if critical else MEDIUM,
            fingerprint="BALANCE_BELOW_THRESHOLD",
            title="Solde prévisionnel sous le seuil " + label,
            message=(f"Le solde prévisionnel descend à {money(min_balance)} {cur} le "
                     f"{fmt_date(base['min_balance_date'])}, sous le seuil {label} de "
                     f"{money(threshold)} {cur}."),
            rule=f"Solde prévisionnel minimum < seuil {label} de l'entreprise.",
            metrics={"min_balance": min_balance, "min_balance_date": base["min_balance_date"],
                     "threshold": threshold, "gap_to_threshold": threshold - min_balance,
                     "horizon_days": inp.horizon_days},
            evidence=_outflows(inp.timeline, base["min_balance_date"], s.max_evidence),
        ))

    stress = inp.stress
    if min_balance >= 0 and stress and stress["min_balance"] < 0:
        receivables = [i for i in inp.invoices if i.direction == RECEIVABLE
                       and i.due_date <= inp.today + timedelta(days=inp.horizon_days)]
        out.append(Risk(
            type="LIQUIDITY_STRESS", severity=MEDIUM, fingerprint="LIQUIDITY_STRESS",
            title="Solde négatif si les clients paient en retard",
            message=(f"Si les clients paient avec {inp.stress_delay_days} jours de retard, le solde "
                     f"deviendrait négatif le {fmt_date(stress['first_negative_date'])} (minimum "
                     f"{money(stress['min_balance'])} {cur}) : déficit de {money(-stress['min_balance'])} {cur}."),
            rule="Solde minimum < 0 dans le scénario où toutes les créances sont payées avec retard.",
            metrics={"stress_delay_days": inp.stress_delay_days,
                     "stressed_min_balance": stress["min_balance"],
                     "stressed_first_negative_date": stress["first_negative_date"],
                     "risk_gap": -stress["min_balance"], "base_min_balance": min_balance},
            evidence=_invoice_evidence(receivables, s.max_evidence),
        ))
    return out


# --------------------------------------------------------------------------- 2. créances échues
def detect_overdue_receivables(inp: RiskInput, s: RiskSettings) -> list[Risk]:
    groups: dict[str, list] = {}
    for inv in _overdue(inp, RECEIVABLE):
        groups.setdefault(inv.party_key, []).append(inv)
    out = []
    for key, items in groups.items():
        days = max((inp.today - i.due_date).days for i in items)
        total = sum((i.remaining for i in items), ZERO)
        severity = HIGH if days >= s.overdue_high_days else MEDIUM if days >= s.overdue_medium_days else LOW
        name = items[0].party_name
        out.append(Risk(
            type="OVERDUE_RECEIVABLE", severity=severity, fingerprint=f"OVERDUE_RECEIVABLE:{key}",
            title=f"Créance échue : {name}",
            message=(f"{name} a {len(items)} facture(s) échue(s) pour {money(total)} {inp.currency}, "
                     f"la plus ancienne depuis {days} jour(s)."),
            rule=(f"Facture client impayée au-delà de l'échéance + {inp.overdue_alert_days} jour(s) de tolérance ; "
                  f"gravité selon le retard maximal ({s.overdue_medium_days} j : moyen, {s.overdue_high_days} j : élevé)."),
            metrics={"overdue_total": total, "overdue_count": len(items), "max_days_overdue": days},
            evidence=_invoice_evidence(items, s.max_evidence),
        ))
    return out


# --------------------------------------------------------------------------- 3. clients qui paient en retard (modèle)
def detect_late_customers(inp: RiskInput, s: RiskSettings) -> list[Risk]:
    upcoming: dict[str, list] = {}
    for inv in inp.invoices:
        if inv.direction == RECEIVABLE and inv.due_date >= inp.today:
            upcoming.setdefault(inv.party_key, []).append(inv)
    out = []
    for hist in inp.histories:
        items = upcoming.get(hist.party_key)
        if not items or len(hist.delays) < s.late_min_invoices:
            continue
        typical = int(Decimal(str(statistics.median(hist.delays))).to_integral_value(ROUND_HALF_UP))
        if typical < s.late_low_days:
            continue
        severity = (HIGH if typical >= s.late_high_days else
                    MEDIUM if typical >= s.late_medium_days else LOW)
        late_ratio = Decimal(sum(1 for x in hist.delays if x > 0)) / len(hist.delays)
        total = sum((i.remaining for i in items), ZERO)
        nearest = min(i.due_date for i in items)
        expected = nearest + timedelta(days=typical)
        out.append(Risk(
            type="CUSTOMER_PAYS_LATE", severity=severity, fingerprint=f"CUSTOMER_PAYS_LATE:{hist.party_key}",
            title=f"Client payant en retard : {hist.party_name}",
            message=(f"{hist.party_name} règle ses factures avec {typical} jour(s) de retard habituel "
                     f"(sur {len(hist.delays)} factures). {money(total)} {inp.currency} sont attendus : "
                     f"paiement probable vers le {fmt_date(expected)} au lieu du {fmt_date(nearest)}."),
            rule=(f"Retard médian historique du client ≥ {s.late_low_days} jours, avec au moins "
                  f"{s.late_min_invoices} factures soldées."),
            metrics={"typical_delay_days": typical, "late_invoice_share_pct": _pct(late_ratio),
                     "sample_size": len(hist.delays), "amount_expected": total,
                     "next_due_date": nearest, "expected_payment_date": expected},
            evidence=_invoice_evidence(items, s.max_evidence),
        ))
    return out


# --------------------------------------------------------------------------- 4. concentration des créances
def detect_concentration(inp: RiskInput, s: RiskSettings) -> list[Risk]:
    receivables = [i for i in inp.invoices if i.direction == RECEIVABLE]
    if len(receivables) < 2:
        return []
    totals: dict[str, Decimal] = {}
    names: dict[str, str] = {}
    for inv in receivables:
        totals[inv.party_key] = totals.get(inv.party_key, ZERO) + inv.remaining
        names[inv.party_key] = inv.party_name
    grand = sum(totals.values(), ZERO)
    if grand <= 0:
        return []
    key, top = max(totals.items(), key=lambda kv: kv[1])
    share = top / grand
    if share < s.concentration_medium:
        return []
    ranking = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:3]
    hhi = sum(((value / grand) ** 2 for value in totals.values()), ZERO)
    return [Risk(
        type="RECEIVABLE_CONCENTRATION", fingerprint="RECEIVABLE_CONCENTRATION",
        severity=HIGH if share >= s.concentration_high else MEDIUM,
        title="Concentration des créances sur un client",
        message=(f"{names[key]} représente {_pct(share)} % des créances ouvertes "
                 f"({money(top)} sur {money(grand)} {inp.currency})."),
        rule=(f"Part du premier client ≥ {_pct(s.concentration_medium)} % (moyen) ou "
              f"{_pct(s.concentration_high)} % (élevé), avec au moins 2 factures ouvertes."),
        metrics={"top_customer": names[key], "top_share_pct": _pct(share), "top_amount": top,
                 "total_receivables": grand, "customers": len(totals),
                 "herfindahl_index": hhi.quantize(Decimal("0.001"))},
        evidence=[{"kind": "customer", "customer": names[k], "amount": v, "share_pct": _pct(v / grand)}
                  for k, v in ranking],
    )]


# --------------------------------------------------------------------------- 5. factures fournisseurs groupées
def detect_payables_cluster(inp: RiskInput, s: RiskSettings) -> list[Risk]:
    if not inp.balance_known or inp.balance <= 0:
        return []  # un solde négatif est déjà couvert par les risques de liquidité
    end = inp.today + timedelta(days=inp.horizon_days)
    items = sorted(
        ((max(i.due_date, inp.today), i) for i in inp.invoices if i.direction == PAYABLE and i.due_date <= end),
        key=lambda pair: pair[0],
    )
    best = None
    for start, _ in items:
        stop = start + timedelta(days=s.cluster_window_days)
        members = [inv for day, inv in items if start <= day < stop]
        total = sum((m.remaining for m in members), ZERO)
        if len(members) >= 2 and (best is None or total > best[0]):
            best = (total, start, members)
    if best is None:
        return []
    total, start, members = best
    ratio = total / inp.balance
    if ratio < s.cluster_medium:
        return []
    last = start + timedelta(days=s.cluster_window_days - 1)
    return [Risk(
        type="PAYABLES_CLUSTER", fingerprint="PAYABLES_CLUSTER",
        severity=HIGH if ratio >= s.cluster_high else MEDIUM,
        title="Factures fournisseurs arrivant à échéance simultanément",
        message=(f"{len(members)} factures fournisseurs ({money(total)} {inp.currency}) sont à payer du "
                 f"{fmt_date(start)} au {fmt_date(last)}, soit {_pct(ratio)} % du solde actuel "
                 f"({money(inp.balance)} {inp.currency})."),
        rule=(f"Somme des dettes échues dans une fenêtre de {s.cluster_window_days} jours ≥ "
              f"{_pct(s.cluster_medium)} % du solde (moyen) ou {_pct(s.cluster_high)} % (élevé)."),
        metrics={"window_start": start, "window_end": last, "invoice_count": len(members),
                 "cluster_total": total, "share_of_balance_pct": _pct(ratio), "balance": inp.balance},
        evidence=_invoice_evidence(members, s.max_evidence),
    )]


def detect_overdue_payables(inp: RiskInput, s: RiskSettings) -> list[Risk]:
    items = _overdue(inp, PAYABLE)
    if not items:
        return []
    total = sum((i.remaining for i in items), ZERO)
    days = max((inp.today - i.due_date).days for i in items)
    cannot_pay = inp.balance_known and total > inp.balance
    return [Risk(
        type="OVERDUE_PAYABLES", fingerprint="OVERDUE_PAYABLES",
        severity=HIGH if cannot_pay or days >= s.overdue_high_days else MEDIUM,
        title="Dettes fournisseurs échues",
        message=(f"{len(items)} facture(s) fournisseur(s) sont échues pour {money(total)} {inp.currency}, "
                 f"la plus ancienne depuis {days} jour(s)."),
        rule=("Dette échue au-delà de la tolérance ; gravité élevée si elle dépasse le solde ou date de "
              f"plus de {s.overdue_high_days} jours."),
        metrics={"overdue_total": total, "overdue_count": len(items), "max_days_overdue": days,
                 "exceeds_balance": bool(cannot_pay)},
        evidence=_invoice_evidence(items, s.max_evidence),
    )]


# --------------------------------------------------------------------------- 6. dépenses inhabituelles (médiane / MAD)
def detect_expense_surge(inp: RiskInput, s: RiskSettings) -> list[Risk]:
    first, today, size = inp.first_tx_date, inp.today, s.expense_window_days
    if first is None:
        return []
    history_days = (today - first).days

    totals: dict[int, Decimal] = {}
    by_cat: dict[int, dict[str, Decimal]] = {}
    for day, amount, category in inp.tx_rows:
        if amount >= 0:
            continue
        k = (today - day).days // size
        if not 0 <= k <= 6:
            continue
        totals[k] = totals.get(k, ZERO) + (-amount)
        bucket = by_cat.setdefault(k, {})
        label = category or UNCATEGORIZED
        bucket[label] = bucket.get(label, ZERO) + (-amount)

    # une fenêtre de référence n'est utilisable que si l'historique la couvre entièrement
    baseline_ks = [k for k in range(1, 7) if history_days >= size * (k + 1) - 1]
    if len(baseline_ks) < s.expense_min_windows:
        return []
    baseline = [totals.get(k, ZERO) for k in baseline_ks]
    median = statistics.median(baseline)
    current = totals.get(0, ZERO)
    increase = current - median

    if median == 0:
        if current < s.expense_min_increase * 4:
            return []
        ratio, severity = None, MEDIUM
    else:
        ratio = current / median
        if ratio < s.expense_ratio_medium or increase < s.expense_min_increase:
            return []
        severity = HIGH if ratio >= s.expense_ratio_high else MEDIUM

    mad = statistics.median([abs(x - median) for x in baseline])
    robust_z = ((current - median) / (Decimal("1.4826") * mad)).quantize(Decimal("0.1")) if mad > 0 else None

    categories = set(by_cat.get(0, {}))
    breakdown = []
    for label in categories:
        now = by_cat.get(0, {}).get(label, ZERO)
        avg = sum((by_cat.get(k, {}).get(label, ZERO) for k in baseline_ks), ZERO) / len(baseline_ks)
        if now - avg > 0:
            breakdown.append({"kind": "category", "category": label, "current": now,
                              "baseline_average": avg.quantize(Decimal("0.001")), "increase": now - avg})
    breakdown.sort(key=lambda item: item["increase"], reverse=True)

    ratio_text = f"{ratio.quantize(Decimal('0.1'))} fois" if ratio is not None else "bien plus"
    return [Risk(
        type="EXPENSE_SURGE", fingerprint="EXPENSE_SURGE", severity=severity,
        title="Augmentation inhabituelle des dépenses",
        message=(f"Les dépenses des {size} derniers jours atteignent {money(current)} {inp.currency}, "
                 f"soit {ratio_text} la médiane habituelle ({money(median)} {inp.currency})."),
        rule=(f"Dépenses de la période ≥ {s.expense_ratio_medium} × la médiane des {len(baseline_ks)} périodes "
              f"précédentes (moyen) ou {s.expense_ratio_high} × (élevé), avec une hausse d'au moins "
              f"{money(s.expense_min_increase)}."),
        metrics={"current_period_total": current, "baseline_median": median, "increase": increase,
                 "ratio": ratio.quantize(Decimal("0.01")) if ratio is not None else None,
                 "robust_z_score": robust_z, "baseline_periods": len(baseline_ks), "period_days": size},
        evidence=breakdown[:3],
    )]


# --------------------------------------------------------------------------- 7. baisse progressive des liquidités
def _slope(values: list[Decimal]) -> Decimal:
    n = len(values)
    mean_x, mean_y = Decimal(n - 1) / 2, sum(values, ZERO) / n
    cov = sum(((Decimal(i) - mean_x) * (y - mean_y) for i, y in enumerate(values)), ZERO)
    var = sum(((Decimal(i) - mean_x) ** 2 for i in range(n)), ZERO)
    return cov / var if var else ZERO


def detect_liquidity_decline(inp: RiskInput, s: RiskSettings) -> list[Risk]:
    first, today = inp.first_tx_date, inp.today
    if first is None:
        return []
    span = (today - first).days
    weeks = 0
    while weeks < 8 and 7 * weeks + 6 <= span:   # semaines entièrement couvertes par l'historique
        weeks += 1
    if weeks < s.decline_min_weeks:
        return []

    nets = [ZERO] * weeks
    for day, amount, _ in inp.tx_rows:
        w = (today - day).days // 7
        if 0 <= w < weeks:
            nets[w] += amount
    nets.reverse()  # de la plus ancienne à la plus récente

    streak = 0
    for value in reversed(nets):
        if value < 0:
            streak += 1
        else:
            break
    mean_recent = sum(nets[-4:], ZERO) / len(nets[-4:])
    burn = -mean_recent if mean_recent < 0 else ZERO
    runway = None
    if inp.balance_known and burn > 0:
        runway = inp.balance / (burn / 7) if inp.balance > 0 else ZERO

    if not (streak >= s.decline_min_streak or (runway is not None and runway <= s.runway_high_days)):
        return []
    if runway is not None and runway <= s.runway_high_days:
        severity = HIGH
    elif runway is not None and runway <= s.runway_medium_days:
        severity = MEDIUM
    else:
        severity = LOW

    message = (f"Le flux net est négatif depuis {streak} semaine(s) consécutive(s) ; sur les 4 dernières "
               f"semaines il est en moyenne de {money(mean_recent)} {inp.currency} par semaine.")
    if runway is not None:
        message += f" Au rythme actuel, le solde de {money(inp.balance)} {inp.currency} couvre environ {int(runway)} jour(s)."
    return [Risk(
        type="LIQUIDITY_DECLINE", fingerprint="LIQUIDITY_DECLINE", severity=severity,
        title="Baisse progressive des liquidités", message=message,
        rule=(f"Au moins {s.decline_min_streak} semaines consécutives de flux net négatif, ou autonomie "
              f"≤ {s.runway_high_days} jours ; gravité selon l'autonomie ({s.runway_high_days} j : élevé, "
              f"{s.runway_medium_days} j : moyen)."),
        metrics={"negative_weeks_streak": streak, "weeks_analyzed": weeks,
                 "average_weekly_net_flow": mean_recent.quantize(Decimal("0.001")),
                 "weekly_burn": burn.quantize(Decimal("0.001")),
                 "runway_days": int(runway) if runway is not None else None,
                 "trend_slope_per_week": _slope(nets).quantize(Decimal("0.001"))},
        evidence=[{"kind": "weekly_net_flow", "weeks_ago": weeks - 1 - i, "net": value}
                  for i, value in enumerate(nets)][-4:],
    )]


# --------------------------------------------------------------------------- 8. écart prévisions / réalisations
def detect_forecast_deviation(inp: RiskInput, s: RiskSettings) -> list[Risk]:
    dev = inp.deviation
    if not dev:
        return []
    predicted, actual, opening = dev["predicted"], dev["actual"], dev["opening"]
    diff = actual - predicted
    if diff >= 0 or -diff < s.deviation_min_amount:
        return []  # seul un solde réel INFÉRIEUR à la prévision est un risque
    base = max(abs(predicted), abs(opening), Decimal(1))
    pct = -diff / base
    if pct < s.deviation_medium:
        return []
    return [Risk(
        type="FORECAST_DEVIATION", fingerprint="FORECAST_DEVIATION",
        severity=HIGH if pct >= s.deviation_high else MEDIUM,
        title="Écart important entre prévision et réalité",
        message=(f"La prévision du {fmt_date(dev['as_of'])} annonçait {money(predicted)} {inp.currency} "
                 f"au {fmt_date(dev['target_date'])} ; le solde réel est de {money(actual)} {inp.currency} "
                 f"(écart de {money(diff)} {inp.currency}, soit {_pct(pct)} %)."),
        rule=(f"Solde réel inférieur à la prévision de plus de {_pct(s.deviation_medium)} % (moyen) ou "
              f"{_pct(s.deviation_high)} % (élevé) de l'ordre de grandeur du solde."),
        metrics={"predicted_balance": predicted, "actual_balance": actual, "deviation": diff,
                 "deviation_pct": _pct(pct), "horizon_days": dev["horizon_days"],
                 "forecast_date": dev["as_of"], "target_date": dev["target_date"]},
        evidence=[{"kind": "previous_forecast", "assessment_id": dev["assessment_id"],
                   "forecast_date": dev["as_of"], "target_date": dev["target_date"]}],
    )]


# --------------------------------------------------------------------------- orchestration
_DETECTORS = (
    detect_liquidity, detect_overdue_receivables, detect_late_customers, detect_concentration,
    detect_payables_cluster, detect_overdue_payables, detect_expense_surge,
    detect_liquidity_decline, detect_forecast_deviation,
)


def run_detectors(inp: RiskInput, settings: RiskSettings | None = None) -> list[Risk]:
    s = settings or RiskSettings()
    risks = [risk for detector in _DETECTORS for risk in detector(inp, s)]
    risks.sort(key=lambda r: -RANK[r.severity])  # tri stable : les plus graves d'abord
    return risks


def overall_level(risks: list[Risk]) -> str:
    return max((r.severity for r in risks), key=RANK.get) if risks else "OK"


def risk_score(risks: list[Risk]) -> int:
    return min(100, sum(WEIGHTS[r.severity] for r in risks))


def stress_delay(histories, s: RiskSettings) -> int:
    """Retard utilisé pour le scénario de stress : au moins la valeur par défaut, ou le retard
    médian réellement observé sur l'ensemble des clients."""
    delays = [d for h in histories for d in h.delays]
    if len(delays) < 5:
        return s.stress_delay_days
    return max(s.stress_delay_days, math.ceil(statistics.median(delays)))