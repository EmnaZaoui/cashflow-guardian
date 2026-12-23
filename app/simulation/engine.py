"""Moteur de simulation : fonctions pures (aucune dépendance Flask ni base de données).

Un scénario = des actions appliquées aux flux prévisionnels (module 5). Le moteur recalcule ensuite
la trésorerie avec la même formule  Solde_t = Solde_(t-1) + Entrées_t - Sorties_t  et compare.
"""
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.risk.detectors import balance_on, fmt_date, money
from app.treasury.engine import FlowEvent, Thresholds, build_timeline, summarize

ZERO = Decimal(0)
CENT = Decimal("0.001")

RECEIVABLE, PAYABLE = "RECEIVABLE", "PAYABLE"
RECURRING_IN, RECURRING_OUT = "RECURRING_IN", "RECURRING_OUT"
SCENARIO_IN, SCENARIO_OUT = "SCENARIO_IN", "SCENARIO_OUT"

CUSTOMER_DELAY = "CUSTOMER_DELAY"
SUPPLIER_DELAY = "SUPPLIER_DELAY"
PAY_INVOICE_NOW = "PAY_INVOICE_NOW"
COLLECT_INVOICE = "COLLECT_INVOICE"
EXPENSE_INCREASE = "EXPENSE_INCREASE"
EXCEPTIONAL_EXPENSE = "EXCEPTIONAL_EXPENSE"
EXCEPTIONAL_INCOME = "EXCEPTIONAL_INCOME"
DEFER_RECURRING_FLOW = "DEFER_RECURRING_FLOW"


class ScenarioError(ValueError):
    """Scénario invalide (message affichable à l'utilisateur)."""

    def __init__(self, message: str, code: str = "invalid_scenario"):
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True)
class Action:
    type: str
    party_key: str | None = None      # client ou fournisseur (clé normalisée)
    invoice_id: str | None = None
    flow_id: str | None = None
    amount: Decimal | None = None
    delay_days: int | None = None
    percent: Decimal | None = None
    on_date: date | None = None
    scope: str = "RECURRING"          # EXPENSE_INCREASE : RECURRING | ALL
    first_only: bool = False          # DEFER_RECURRING_FLOW : seulement la prochaine occurrence
    label: str | None = None


@dataclass(frozen=True)
class SimContext:
    today: date
    horizon_days: int
    opening: Decimal
    thresholds: Thresholds
    invoices: dict                    # id (str) -> facture ouverte (cf. forecast_service.OpenInvoice)
    currency: str = "TND"


@dataclass
class SimResult:
    summary: dict
    timeline: list
    changes: list
    events: list
    warnings: list


# --------------------------------------------------------------------------- helpers
def _days(a: Action) -> int:
    if a.delay_days is None or a.delay_days <= 0:
        raise ScenarioError("Le nombre de jours doit être positif.", "invalid_days")
    return a.delay_days


def _change(a: Action, description: str, amount, affected: int) -> dict:
    return {"action": a.type, "description": description, "amount": amount, "affected_flows": affected}


def _invoice(ctx: SimContext, a: Action, direction: str):
    inv = ctx.invoices.get(a.invoice_id or "")
    if inv is None:
        raise ScenarioError("Facture introuvable ou déjà soldée.", "invoice_not_found")
    if inv.direction != direction:
        raise ScenarioError(
            "Cette action ne s'applique pas à ce type de facture (créance client ou dette fournisseur).",
            "direction_mismatch")
    return inv


def _shift(events, predicate, days: int):
    out, moved = [], []
    for e in events:
        if predicate(e):
            shifted = replace(e, date=e.date + timedelta(days=days))
            out.append(shifted)
            moved.append(shifted)
        else:
            out.append(e)
    return out, moved


def _move(events, inv, amount, new_date: date, inflow: bool):
    """Déplace `amount` du flux d'une facture vers `new_date` ; le reste garde sa date.
    Renvoie (événements, montant déplacé)."""
    inv_id = str(inv.id)
    existing = [e for e in events if e.ref_id == inv_id]
    others = [e for e in events if e.ref_id != inv_id]
    amount = inv.remaining if amount is None else amount
    if amount <= 0 or amount > inv.remaining:
        raise ScenarioError(
            f"Montant invalide : il doit être compris entre 0 et {money(inv.remaining)} "
            "(reste à régler de la facture).", "invalid_amount")
    sign = 1 if inflow else -1
    template = existing[0] if existing else None
    original = sum((abs(e.amount) for e in existing), ZERO)
    moved = min(amount, original) if existing else amount
    kind = template.kind if template else (RECEIVABLE if inflow else PAYABLE)
    label = template.label if template else f"{inv.party_name} — {inv.number}"
    result = others + [FlowEvent(new_date, sign * moved, kind, label, inv_id, False)]
    leftover = original - moved
    if existing and leftover > 0:
        result.append(replace(template, amount=sign * leftover))
    return result, moved


def _pct(value: Decimal) -> str:
    return format(value.normalize(), "f")


# --------------------------------------------------------------------------- actions
def _customer_delay(events, a, ctx):
    days = _days(a)
    if a.invoice_id:
        inv = _invoice(ctx, a, RECEIVABLE)
        inv_id = str(inv.id)
        who = f"{inv.party_name} (facture {inv.number})"

        def target(e):
            return e.kind == RECEIVABLE and e.ref_id == inv_id
    else:
        key = a.party_key
        if not key:
            raise ScenarioError("Client non précisé.", "party_required")
        known = [i for i in ctx.invoices.values() if i.direction == RECEIVABLE and i.party_key == key]
        if not known:
            raise ScenarioError("Aucune créance ouverte pour ce client.", "party_not_found")
        who = known[0].party_name

        def target(e):
            return (e.kind == RECEIVABLE and e.ref_id in ctx.invoices
                    and ctx.invoices[e.ref_id].party_key == key)

    out, moved = _shift(events, target, days)
    total = sum((e.amount for e in moved), ZERO)
    return out, _change(a, f"{who} paie avec {days} jour(s) de retard", total, len(moved))


def _supplier_delay(events, a, ctx):
    days, cur = _days(a), ctx.currency
    if a.invoice_id:
        inv = _invoice(ctx, a, PAYABLE)
        inv_id = str(inv.id)
        if a.amount is not None:  # report partiel
            existing = [e for e in events if e.ref_id == inv_id]
            start = min((e.date for e in existing), default=max(inv.due_date, ctx.today))
            out, moved = _move(events, inv, a.amount, start + timedelta(days=days), inflow=False)
            return out, _change(
                a, f"Report de {money(moved)} {cur} de la facture {inv.number} ({inv.party_name}) "
                   f"de {days} jour(s)", moved, 1)
        out, shifted = _shift(events, lambda e: e.kind == PAYABLE and e.ref_id == inv_id, days)
        total = -sum((e.amount for e in shifted), ZERO)
        return out, _change(
            a, f"Délai supplémentaire de {days} jour(s) pour la facture {inv.number} ({inv.party_name})",
            total, len(shifted))

    key = a.party_key
    if not key:
        raise ScenarioError("Fournisseur non précisé.", "party_required")
    known = [i for i in ctx.invoices.values() if i.direction == PAYABLE and i.party_key == key]
    if not known:
        raise ScenarioError("Aucune dette ouverte pour ce fournisseur.", "party_not_found")

    def target(e):
        return (e.kind == PAYABLE and e.ref_id in ctx.invoices
                and ctx.invoices[e.ref_id].party_key == key)

    out, shifted = _shift(events, target, days)
    total = -sum((e.amount for e in shifted), ZERO)
    return out, _change(
        a, f"{known[0].party_name} accorde {days} jour(s) de délai supplémentaire", total, len(shifted))


def _pay_now(events, a, ctx):
    inv = _invoice(ctx, a, PAYABLE)
    out, moved = _move(events, inv, a.amount, ctx.today, inflow=False)
    return out, _change(
        a, f"Paiement immédiat de {money(moved)} {ctx.currency} : facture {inv.number} ({inv.party_name})",
        moved, 1)


def _collect(events, a, ctx):
    inv = _invoice(ctx, a, RECEIVABLE)
    when = a.on_date or ctx.today
    if when < ctx.today:
        raise ScenarioError("La date d'encaissement ne peut pas être dans le passé.", "invalid_date")
    out, moved = _move(events, inv, a.amount, when, inflow=True)
    return out, _change(
        a, f"Encaissement de {money(moved)} {ctx.currency} de {inv.party_name} "
           f"(facture {inv.number}) le {fmt_date(when)}", moved, 1)


def _expense_increase(events, a, ctx):
    pct = a.percent
    if pct is None or pct <= 0:
        raise ScenarioError("Pourcentage de hausse invalide.", "invalid_percent")
    kinds = {RECURRING_OUT} if a.scope == "RECURRING" else {RECURRING_OUT, PAYABLE, SCENARIO_OUT}
    end = ctx.today + timedelta(days=ctx.horizon_days)
    factor = 1 + pct / 100
    out, extra, count = [], ZERO, 0
    for e in events:
        if e.kind in kinds and e.amount < 0:
            new = (e.amount * factor).quantize(CENT, ROUND_HALF_UP)
            if e.date <= end:
                extra += e.amount - new   # e.amount < 0 : différence positive = sortie supplémentaire
                count += 1
            out.append(replace(e, amount=new))
        else:
            out.append(e)
    scope = "récurrentes" if a.scope == "RECURRING" else "(factures et récurrentes)"
    return out, _change(
        a, f"Dépenses {scope} en hausse de {_pct(pct)} % (+{money(extra)} {ctx.currency} sur la période)",
        extra, count)


def _exceptional(events, a, ctx, inflow: bool):
    if a.amount is None or a.amount <= 0:
        raise ScenarioError("Le montant doit être positif.", "invalid_amount")
    when = a.on_date or ctx.today
    if when < ctx.today:
        raise ScenarioError("La date ne peut pas être dans le passé.", "invalid_date")
    label = a.label or ("Entrée exceptionnelle" if inflow else "Dépense exceptionnelle")
    event = FlowEvent(when, a.amount if inflow else -a.amount,
                      SCENARIO_IN if inflow else SCENARIO_OUT, label, None, False)
    inside = when <= ctx.today + timedelta(days=ctx.horizon_days)
    return events + [event], _change(
        a, f"{label} de {money(a.amount)} {ctx.currency} le {fmt_date(when)}", a.amount, 1 if inside else 0)


def _exceptional_expense(events, a, ctx):
    return _exceptional(events, a, ctx, inflow=False)


def _exceptional_income(events, a, ctx):
    return _exceptional(events, a, ctx, inflow=True)


def _defer_flow(events, a, ctx):
    days = _days(a)
    fid = a.flow_id
    targets = sorted((e for e in events if e.ref_id == fid and e.kind in (RECURRING_OUT, RECURRING_IN)),
                     key=lambda e: e.date)
    first = targets[0] if targets else None

    def target(e):
        return (e.ref_id == fid and e.kind in (RECURRING_OUT, RECURRING_IN)
                and (not a.first_only or e == first))

    out, moved = _shift(events, target, days)
    label = first.label if first else "flux récurrent"
    total = sum((abs(e.amount) for e in moved), ZERO)
    scope = "de la prochaine échéance" if a.first_only else "des échéances"
    return out, _change(a, f"Report {scope} « {label} » de {days} jour(s)", total, len(moved))


_HANDLERS = {
    CUSTOMER_DELAY: _customer_delay,
    SUPPLIER_DELAY: _supplier_delay,
    PAY_INVOICE_NOW: _pay_now,
    COLLECT_INVOICE: _collect,
    EXPENSE_INCREASE: _expense_increase,
    EXCEPTIONAL_EXPENSE: _exceptional_expense,
    EXCEPTIONAL_INCOME: _exceptional_income,
    DEFER_RECURRING_FLOW: _defer_flow,
}


# --------------------------------------------------------------------------- simulation
def apply_actions(events, actions, ctx):
    current, changes = list(events), []
    for action in actions:
        handler = _HANDLERS.get(action.type)
        if handler is None:
            raise ScenarioError(f"Type d'action inconnu : {action.type}", "unknown_action")
        current, change = handler(current, action, ctx)
        changes.append(change)
    return current, changes


def simulate(ctx: SimContext, events, actions) -> SimResult:
    scenario_events, changes = apply_actions(events, actions, ctx)
    timeline = build_timeline(ctx.opening, ctx.today, ctx.horizon_days, scenario_events)
    summary = summarize(ctx.opening, timeline, ctx.today, ctx.horizon_days, ctx.thresholds)
    warnings = [f"Sans effet sur la période : {c['description']}." for c in changes if not c["affected_flows"]]
    return SimResult(summary, timeline, changes, scenario_events, warnings)


# --------------------------------------------------------------------------- comparaison
def compare(before: dict, after: dict) -> dict:
    min_delta = after["min_balance"] - before["min_balance"]
    close_delta = after["closing_balance"] - before["closing_balance"]
    if min_delta > 0 or (min_delta == 0 and close_delta > 0):
        verdict = "IMPROVED"
    elif min_delta < 0 or (min_delta == 0 and close_delta < 0):
        verdict = "WORSENED"
    else:
        verdict = "UNCHANGED"
    return {
        "verdict": verdict,
        "min_balance_before": before["min_balance"],
        "min_balance_after": after["min_balance"],
        "min_balance_delta": min_delta,
        "closing_balance_delta": close_delta,
        "inflow_delta": after["total_inflow"] - before["total_inflow"],
        "outflow_delta": after["total_outflow"] - before["total_outflow"],
        "status_before": before["status"],
        "status_after": after["status"],
        "first_negative_date_before": before["first_negative_date"],
        "first_negative_date_after": after["first_negative_date"],
        "deficit_before": max(-before["min_balance"], ZERO),
        "deficit_after": max(-after["min_balance"], ZERO),
    }


def impact_messages(before: dict, after: dict, currency: str) -> list[str]:
    out = []
    b, a = before["min_balance"], after["min_balance"]
    if a != b:
        out.append(f"Le solde minimum prévu passe de {money(b)} à {money(a)} {currency} "
                   f"(le {fmt_date(after['min_balance_date'])}).")
    else:
        out.append(f"Le solde minimum prévu reste de {money(a)} {currency}.")
    bn, an = before["first_negative_date"], after["first_negative_date"]
    if bn is None and an is not None:
        out.append(f"Le solde deviendrait négatif le {fmt_date(an)}.")
    elif bn is not None and an is None:
        out.append("Le déficit est supprimé : le solde reste positif sur toute la période.")
    elif bn is not None and an is not None and bn != an:
        out.append(f"Le premier jour de déficit passe du {fmt_date(bn)} au {fmt_date(an)}.")
    if before["status"] != after["status"]:
        out.append(f"Statut de trésorerie : {before['status']} → {after['status']}.")
    delta = after["closing_balance"] - before["closing_balance"]
    if delta != 0:
        out.append(f"Le solde à la fin de l'horizon varie de {money(delta)} {currency}.")
    return out


def day_by_day(base: SimResult, scenario: SimResult, ctx: SimContext) -> list[dict]:
    days = sorted({e.date for e in base.timeline} | {e.date for e in scenario.timeline})
    rows = []
    for day in days:
        b = balance_on(base.timeline, ctx.opening, day)
        s = balance_on(scenario.timeline, ctx.opening, day)
        rows.append({"date": day, "before": b, "after": s, "delta": s - b})
    return rows