"""Moteur de recommandations : fonctions pures (aucune dépendance Flask ni base de données).

1. diagnose   : y a-t-il un déficit ou un franchissement de seuil à corriger ?
2. propose    : candidats générés PAR RÈGLES (encaisser, négocier un délai, reporter une dépense).
3. evaluate   : chaque candidat est TESTÉ par le simulateur ; ceux qui n'améliorent rien sont écartés.
4. compose    : plan combiné (les moins coûteuses d'abord), re-simulé en bloc.
Aucun LLM ici : le niveau, les chiffres et le choix des actions sont déterministes.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from app.extraction.parsers import norm
from app.risk.detectors import fmt_date, money
from app.simulation import engine as sim
from app.simulation.engine import Action, ScenarioError, SimContext

ZERO = Decimal(0)
RECEIVABLE, PAYABLE = "RECEIVABLE", "PAYABLE"

ESSENTIAL_KEYS = (
    "salaire", "paie", "loyer", "impot", "taxe", "tax", "tva", "cnss", "steg", "sonede", "assurance",
    "rent", "payroll", "salary", "electricit", "gaz", "eau", "credit", "emprunt", "leasing", "pret",
)

_ADVICE = {
    "RECEIVABLE_CONCENTRATION": (
        "Réduire la dépendance à un seul client",
        "Pistes : diversifier le portefeuille clients, demander des acomptes ou fractionner la "
        "facturation du client principal."),
    "CUSTOMER_PAYS_LATE": (
        None,
        "Pistes : raccourcir les délais accordés, demander un acompte ou relancer avant l'échéance."),
    "EXPENSE_SURGE": (
        "Analyser la hausse des dépenses",
        "Pistes : examiner les catégories en hausse (détail dans l'alerte) et repérer les dépenses "
        "non récurrentes."),
    "FORECAST_DEVIATION": (
        "Fiabiliser les données de prévision",
        "Pistes : importer les derniers relevés et factures, et rapprocher les règlements non affectés."),
}


@dataclass(frozen=True)
class RecoSettings:
    supplier_delay_days: int = 30
    defer_days: int = 30
    max_collect: int = 3
    max_supplier: int = 3
    max_defer: int = 2
    max_advice: int = 4

    @classmethod
    def from_mapping(cls, cfg) -> "RecoSettings":
        d = cls()
        return cls(
            supplier_delay_days=int(cfg.get("RECO_SUPPLIER_DELAY_DAYS", d.supplier_delay_days)),
            defer_days=int(cfg.get("RECO_DEFER_DAYS", d.defer_days)),
            max_collect=int(cfg.get("RECO_MAX_COLLECT", d.max_collect)),
            max_supplier=int(cfg.get("RECO_MAX_SUPPLIER", d.max_supplier)),
            max_defer=int(cfg.get("RECO_MAX_DEFER", d.max_defer)),
        )


@dataclass(frozen=True)
class FlowInfo:
    id: str
    label: str
    direction: str           # INFLOW | OUTFLOW
    amount: Decimal
    category: str | None
    frequency: str


@dataclass
class RecoInput:
    ctx: SimContext
    events: list             # flux de référence (FlowEvent)
    flows: list              # FlowInfo
    risks: list              # risques du module 6 (dicts JSON), pour les conseils non chiffrés
    reference: str           # BASE | STRESS
    stress_delay_days: int
    balance_known: bool
    settings: RecoSettings = field(default_factory=RecoSettings)


@dataclass
class Candidate:
    key: str
    kind: str                # COLLECT | SUPPLIER_DELAY | DEFER_EXPENSE | ADVICE | FINANCING
    tier: int                # 1 = le moins coûteux
    title: str
    actions: list = field(default_factory=list)
    facts: dict = field(default_factory=dict)
    text: str | None = None  # justification fixe (conseils non simulés)
    evaluation: dict | None = None


# --------------------------------------------------------------------------- diagnostic
def is_essential(text: str) -> bool:
    for token in norm(text).split():
        for key in ESSENTIAL_KEYS:
            if (len(key) <= 3 and token == key) or (len(key) > 3 and token.startswith(key)):
                return True
    return False


def diagnose(inp: RecoInput, summary: dict) -> dict:
    floor = max(inp.ctx.thresholds.low, ZERO)
    min_balance = summary["min_balance"]
    needs = bool(inp.balance_known and min_balance < floor)
    trouble = None
    if needs:
        trouble = summary["first_negative_date"] if floor <= 0 else summary["first_below_low_date"]
        trouble = trouble or summary["min_balance_date"]
    return {
        "needs_action": needs,
        "floor": floor,
        "needed": floor - min_balance if needs else ZERO,
        "reference": inp.reference,
        "stress_delay_days": inp.stress_delay_days,
        "trouble_date": trouble,
        "min_balance": min_balance,
        "min_balance_date": summary["min_balance_date"],
        "status": summary["status"],
        "horizon_days": summary["horizon_days"],
    }


# --------------------------------------------------------------------------- candidats
def _planned(events, ref_id: str):
    dates = [e.date for e in events if e.ref_id == ref_id]
    return min(dates) if dates else None


def _collections(inp: RecoInput, diag: dict) -> list[Candidate]:
    ctx, cfg = inp.ctx, inp.settings
    deadline = max(diag["trouble_date"], ctx.today)   # date limite : le solde est un solde de fin de journée
    rows = []
    for inv in ctx.invoices.values():
        if inv.direction != RECEIVABLE:
            continue
        planned = _planned(inp.events, str(inv.id))
        if planned is not None and planned <= deadline:
            continue  # déjà attendue à temps
        rows.append((inv.due_date >= ctx.today, -inv.remaining, inv, planned))
    rows.sort(key=lambda r: (r[0], r[1]))  # échues d'abord, puis plus gros montants

    out = []
    for not_overdue, _, inv, planned in rows[: cfg.max_collect]:
        out.append(Candidate(
            key=f"COLLECT:{inv.id}", kind="COLLECT", tier=1,
            title=f"Encaisser la facture {inv.number} de {inv.party_name} "
                  f"({money(inv.remaining)} {ctx.currency})",
            actions=[Action(type=sim.COLLECT_INVOICE, invoice_id=str(inv.id), on_date=deadline)],
            facts={"customer": inv.party_name, "invoice_number": inv.number, "amount": inv.remaining,
                   "due_date": inv.due_date,
                   "days_overdue": 0 if not_overdue else (ctx.today - inv.due_date).days,
                   "collect_by": deadline, "planned_date": planned,
                   "excluded_from_forecast": planned is None}))
    return out


def _supplier_delays(inp: RecoInput, diag: dict) -> list[Candidate]:
    ctx, cfg = inp.ctx, inp.settings
    limit = diag["min_balance_date"]
    rows = []
    for inv in ctx.invoices.values():
        if inv.direction != PAYABLE:
            continue
        planned = _planned(inp.events, str(inv.id))
        if planned is None or planned > limit:
            continue  # ne pèse pas sur le creux de trésorerie
        rows.append((-inv.remaining, inv, planned))
    rows.sort(key=lambda r: r[0])

    out = []
    for _, inv, planned in rows[: cfg.max_supplier]:
        new_date = planned + sim.timedelta(days=cfg.supplier_delay_days)
        out.append(Candidate(
            key=f"SUPPLIER_DELAY:{inv.id}", kind="SUPPLIER_DELAY", tier=2,
            title=f"Négocier {cfg.supplier_delay_days} jours de délai avec {inv.party_name} "
                  f"(facture {inv.number}, {money(inv.remaining)} {ctx.currency})",
            actions=[Action(type=sim.SUPPLIER_DELAY, invoice_id=str(inv.id),
                            delay_days=cfg.supplier_delay_days)],
            facts={"supplier": inv.party_name, "invoice_number": inv.number, "amount": inv.remaining,
                   "planned_date": planned, "delay_days": cfg.supplier_delay_days, "new_date": new_date}))
    return out


def _deferrals(inp: RecoInput, diag: dict) -> list[Candidate]:
    cfg, limit = inp.settings, diag["min_balance_date"]
    rows = []
    for flow in inp.flows:
        if flow.direction != "OUTFLOW" or is_essential(f"{flow.label} {flow.category or ''}"):
            continue
        dates = sorted(e.date for e in inp.events if e.ref_id == flow.id and e.date <= limit)
        if dates:
            rows.append((-flow.amount, flow, dates[0]))
    rows.sort(key=lambda r: r[0])

    out = []
    for _, flow, next_date in rows[: cfg.max_defer]:
        out.append(Candidate(
            key=f"DEFER_EXPENSE:{flow.id}", kind="DEFER_EXPENSE", tier=3,
            title=f"Reporter la prochaine échéance « {flow.label} » ({money(flow.amount)} {inp.ctx.currency})",
            actions=[Action(type=sim.DEFER_RECURRING_FLOW, flow_id=flow.id,
                            delay_days=cfg.defer_days, first_only=True)],
            facts={"label": flow.label, "amount": flow.amount, "next_date": next_date,
                   "delay_days": cfg.defer_days,
                   "new_date": next_date + sim.timedelta(days=cfg.defer_days)}))
    return out


def _advice(inp: RecoInput) -> list[Candidate]:
    out = []
    for risk in inp.risks:
        entry = _ADVICE.get(risk.get("type"))
        if entry is None or len(out) >= inp.settings.max_advice:
            continue
        title, tip = entry
        if title is None:  
            name = str(risk.get("title", "")).split(":", 1)[-1].strip()
            title = f"Sécuriser les paiements de {name}"
        out.append(Candidate(
            key=f"ADVICE:{risk.get('fingerprint')}", kind="ADVICE", tier=4, title=title,
            facts={"risk_type": risk["type"], "severity": risk.get("severity"),
                   "message": risk.get("message"), "metrics": risk.get("metrics") or {}},
            text=f"{risk.get('message', '')} {tip}".strip()))
    return out


def propose(inp: RecoInput, diag: dict) -> list[Candidate]:
    candidates: list[Candidate] = []
    if diag["needs_action"]:
        candidates += _collections(inp, diag) + _supplier_delays(inp, diag) + _deferrals(inp, diag)
    return candidates + _advice(inp)


# --------------------------------------------------------------------------- évaluation par simulation
def evaluate_candidates(candidates, diag, simulate, reference):
    """Teste chaque candidat avec le simulateur. Écarte ceux qui n'améliorent pas le solde minimum."""
    kept, warnings = [], []
    for c in candidates:
        if not c.actions:
            kept.append(c)
            continue
        try:
            result = simulate(c.actions)
        except ScenarioError as exc:
            warnings.append(f"Recommandation ignorée ({c.title}) : {exc.message}")
            continue
        before, after = reference.summary, result.summary
        improvement = after["min_balance"] - before["min_balance"]
        if improvement <= 0:
            continue
        c.evaluation = {
            "before": before, "after": after, "comparison": sim.compare(before, after),
            "changes": result.changes, "improvement": improvement,
            "resolves": after["min_balance"] >= diag["floor"],
        }
        kept.append(c)
    return kept, warnings


def compose_plan(diag, candidates, simulate, reference):
    """Choisit les actions les moins coûteuses d'abord et re-simule la combinaison à chaque ajout
    (les effets ne s'additionnent pas toujours)."""
    usable = [c for c in candidates if c.evaluation]
    if not diag["needs_action"] or not usable:
        return None
    ordered = sorted(usable, key=lambda c: (c.tier, -c.evaluation["improvement"]))
    chosen, actions, current = [], [], reference
    for c in ordered:
        trial_actions = actions + list(c.actions)
        try:
            trial = simulate(trial_actions)
        except ScenarioError:
            continue
        if trial.summary["min_balance"] <= current.summary["min_balance"]:
            continue  # aucun gain marginal
        chosen.append(c)
        actions, current = trial_actions, trial
        if current.summary["min_balance"] >= diag["floor"]:
            break
    if not chosen:
        return None
    after = current.summary
    return {
        "keys": [c.key for c in chosen],
        "actions": actions,
        "before": reference.summary,
        "after": after,
        "comparison": sim.compare(reference.summary, after),
        "changes": current.changes,
        "resolved": after["min_balance"] >= diag["floor"],
        "residual_gap": max(diag["floor"] - after["min_balance"], ZERO),
    }


# --------------------------------------------------------------------------- textes (règles)
def rationale(c: Candidate, diag: dict, cur: str) -> str:
    if c.text:
        return c.text
    f, ev = c.facts, c.evaluation
    effect = (f"ferait passer le solde minimum prévu de {money(ev['before']['min_balance'])} à "
              f"{money(ev['after']['min_balance'])} {cur}")
    effect += " et lèverait le risque identifié." if ev["resolves"] else "."
    if c.kind == "COLLECT":
        text = (f"{f['customer']} doit encore {money(f['amount'])} {cur} (facture {f['invoice_number']}, "
                f"échéance du {fmt_date(f['due_date'])}")
        text += f", en retard de {f['days_overdue']} jour(s))." if f["days_overdue"] else ")."
        if f["excluded_from_forecast"]:
            text += " Cette créance échue n'est pas comptée dans la prévision."
        else:
            text += f" Le règlement est actuellement attendu le {fmt_date(f['planned_date'])}."
        text += f" Un encaissement au plus tard le {fmt_date(f['collect_by'])} {effect}"
    elif c.kind == "SUPPLIER_DELAY":
        text = (f"La facture {f['invoice_number']} de {f['supplier']} ({money(f['amount'])} {cur}) est à payer "
                f"le {fmt_date(f['planned_date'])}. Un délai de {f['delay_days']} jour(s) "
                f"(nouvelle échéance le {fmt_date(f['new_date'])}) {effect}")
    else:  # DEFER_EXPENSE
        text = (f"« {f['label']} » ({money(f['amount'])} {cur}) est prévu le {fmt_date(f['next_date'])} et n'est "
                f"pas classé parmi les dépenses essentielles. Le reporter de {f['delay_days']} jour(s) "
                f"(au {fmt_date(f['new_date'])}) {effect}")
    if diag["reference"] == "STRESS":
        text += (f" Calcul réalisé dans le scénario où les clients paient avec "
                 f"{diag['stress_delay_days']} jour(s) de retard.")
    return text


def financing_candidate(residual: Decimal, cur: str) -> Candidate:
    return Candidate(
        key="FINANCING", kind="FINANCING", tier=5, title="Étudier un financement à court terme",
        facts={"residual_gap": residual},
        text=(f"Les actions simulées ne couvrent pas tout le besoin : il resterait {money(residual)} {cur} "
              "à financer. Pistes : découvert autorisé, escompte d'effets, crédit de campagne, à étudier "
              "avec ta banque."))


def outcome_of(inp: RecoInput, diag: dict, plan) -> str:
    if not inp.balance_known:
        return "NO_DATA"
    if not diag["needs_action"]:
        return "NO_ACTION"
    if plan is None:
        return "NO_SOLUTION"
    return "RESOLVED" if plan["resolved"] else "PARTIAL"


def plan_summary(outcome: str, diag: dict, plan, cur: str) -> str:
    stress = diag["reference"] == "STRESS"
    context = (f" dans le scénario où les clients paient avec {diag['stress_delay_days']} jour(s) de retard"
               if stress else "")
    if outcome == "NO_DATA":
        return "Solde inconnu : enregistre ton solde actuel pour obtenir des recommandations chiffrées."
    if outcome == "NO_ACTION":
        return "Aucun déficit ni franchissement de seuil prévu sur l'horizon : aucune action urgente."
    if outcome == "NO_SOLUTION":
        return (f"Un manque de {money(diag['needed'])} {cur} est prévu{context}, et aucune action simulée "
                "ne l'améliore : un financement externe est à étudier.")
    head = (f"{len(plan['keys'])} action(s) simulée(s) feraient passer le solde minimum prévu de "
            f"{money(plan['before']['min_balance'])} à {money(plan['after']['min_balance'])} {cur}{context}.")
    if outcome == "RESOLVED":
        return head + " Le risque identifié serait levé. Propositions à valider par le responsable financier."
    return (head + f" Il resterait {money(plan['residual_gap'])} {cur} à couvrir. "
            "Propositions à valider par le responsable financier.")


# --------------------------------------------------------------------------- assemblage
def build_records(candidates, plan_keys, diag, cur) -> list[dict]:
    order = {key: i for i, key in enumerate(plan_keys)}

    def sort_key(c):
        if c.evaluation:
            return (0 if c.key in order else 1, order.get(c.key, 0), c.tier, -c.evaluation["improvement"])
        return (2, 0, c.tier, 0)

    records = []
    for index, c in enumerate(sorted(candidates, key=sort_key), start=1):
        records.append({
            "key": c.key, "kind": c.kind, "tier": c.tier, "priority": index, "title": c.title,
            "rationale": rationale(c, diag, cur), "actions": c.actions, "facts": c.facts,
            "simulated": bool(c.actions), "in_plan": c.key in order, "simulation": c.evaluation,
        })
    return records


def assemble(inp: RecoInput, diag: dict, candidates, plan, warnings) -> dict:
    cur = inp.ctx.currency
    outcome = outcome_of(inp, diag, plan)
    candidates = list(candidates)
    if outcome in ("NO_SOLUTION", "PARTIAL"):
        residual = plan["residual_gap"] if plan else diag["needed"]
        candidates.append(financing_candidate(residual, cur))
    plan_keys = plan["keys"] if plan else []
    return {
        "outcome": outcome,
        "diagnosis": diag,
        "summary": plan_summary(outcome, diag, plan, cur),
        "plan": plan,
        "recommendations": build_records(candidates, plan_keys, diag, cur),
        "warnings": list(warnings),
    }