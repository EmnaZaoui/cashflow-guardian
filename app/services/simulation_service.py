"""Simulation de scénarios : contexte de trésorerie, résolution des actions, comparaison avant / après."""
from dataclasses import dataclass
from datetime import date

from app.errors import ApiError
from app.extensions import db
from app.models import Party
from app.models.finance import PartyKind
from app.models.simulation import Simulation
from app.models.treasury import RecurringFlow
from app.services.balance_service import ZERO, BalanceInfo, d3, resolve_balance
from app.services.forecast_service import ForecastOptions, load_events, open_invoices
from app.simulation import engine as sim
from app.treasury.engine import Thresholds, jsonable
from app.utils.db import commit_or_conflict


@dataclass
class Prepared:
    ctx: sim.SimContext
    events: list
    info: dict
    balance: BalanceInfo


def prepare(company, opts: ForecastOptions, today: date) -> Prepared:
    """Même point de départ que la prévision du module 5 : solde réel + flux prévisionnels."""
    currency = company.settings.currency
    thresholds = Thresholds(d3(company.settings.low_balance_threshold),
                            d3(company.settings.critical_balance_threshold))
    balance = resolve_balance(company.id, today, currency)
    events, info = load_events(company.id, today, opts, currency)
    invoices = [i for i in open_invoices(company.id) if i.currency == currency]
    ctx = sim.SimContext(
        today=today, horizon_days=opts.horizon_days, opening=balance.amount, thresholds=thresholds,
        invoices={str(i.id): i for i in invoices}, currency=currency)
    return Prepared(ctx, events, info, balance)


def _main_customer(ctx: sim.SimContext):
    totals, names = {}, {}
    for inv in ctx.invoices.values():
        if inv.direction == sim.RECEIVABLE:
            totals[inv.party_key] = totals.get(inv.party_key, ZERO) + inv.remaining
            names[inv.party_key] = inv.party_name
    if not totals:
        raise ApiError("Aucune créance ouverte : précise un client ou une facture.", 422, "no_receivables")
    key = max(totals, key=totals.get)
    return key, names[key]


def _resolve_actions(company, schemas, ctx: sim.SimContext):
    """Transforme les actions de l'API en actions du moteur (identifiants vérifiés par entreprise)."""
    actions, notes = [], []
    for index, a in enumerate(schemas):
        party_key = None
        invoice_id = str(a.invoice_id) if a.invoice_id else None
        flow_id = str(a.flow_id) if a.flow_id else None

        if a.party_id:
            party = db.session.scalar(db.select(Party).where(
                Party.id == a.party_id, Party.company_id == company.id))
            if party is None:
                raise ApiError("Client ou fournisseur introuvable.", 404, "not_found")
            expected = (PartyKind.CUSTOMER if a.type == sim.CUSTOMER_DELAY else PartyKind.SUPPLIER).value
            if party.kind != expected:
                raise ApiError("Ce tiers n'a pas le bon type pour cette action "
                               f"({'client' if expected == 'CUSTOMER' else 'fournisseur'} attendu).",
                               422, "party_kind_mismatch")
            party_key = party.name_key

        if a.type == sim.CUSTOMER_DELAY and not party_key and not invoice_id:
            party_key, name = _main_customer(ctx)
            notes.append({"action": index, "type": a.type, "info": f"Client principal retenu : {name}."})

        if invoice_id and invoice_id not in ctx.invoices:
            raise ApiError("Facture introuvable ou déjà soldée.", 404, "not_found")
        if flow_id:
            exists = db.session.scalar(db.select(RecurringFlow.id).where(
                RecurringFlow.id == a.flow_id, RecurringFlow.company_id == company.id,
                RecurringFlow.is_active.is_(True)))
            if exists is None:
                raise ApiError("Flux récurrent introuvable ou inactif.", 404, "not_found")

        actions.append(sim.Action(
            type=a.type, party_key=party_key, invoice_id=invoice_id, flow_id=flow_id, amount=a.amount,
            delay_days=a.delay_days, percent=a.percent, on_date=a.on_date, scope=a.scope,
            first_only=a.first_only, label=a.label))
    return actions, notes


def run(company, spec, actor=None, today: date | None = None) -> dict:
    today = today or date.today()
    horizon = spec.horizon or company.settings.forecast_horizon_days
    opts = ForecastOptions(
        horizon_days=horizon, receivable_delay_days=spec.receivable_delay_days,
        payable_delay_days=spec.payable_delay_days,
        include_overdue_receivables=spec.include_overdue_receivables,
        include_recurring=spec.include_recurring)
    prep = prepare(company, opts, today)
    actions, notes = _resolve_actions(company, spec.actions, prep.ctx)

    try:
        base = sim.simulate(prep.ctx, prep.events, [])
        scenario = sim.simulate(prep.ctx, prep.events, actions)
    except sim.ScenarioError as exc:
        raise ApiError(exc.message, 422, exc.code)

    warnings = (prep.balance.warnings + prep.info["warnings"]
                + [{"code": "NO_EFFECT", "message": w} for w in scenario.warnings])
    result = jsonable({
        "id": None, "saved": False,
        "as_of": today, "currency": prep.ctx.currency, "horizon_days": horizon,
        "balance": prep.balance, "assumptions": opts,
        "actions": actions, "notes": notes, "changes": scenario.changes,
        "before": base.summary, "after": scenario.summary,
        "comparison": sim.compare(base.summary, scenario.summary),
        "impact": sim.impact_messages(base.summary, scenario.summary, prep.ctx.currency),
        "timeline": sim.day_by_day(base, scenario, prep.ctx),
        "warnings": warnings,
    })

    if spec.save:
        name = (spec.name or "; ".join(c["description"] for c in scenario.changes)[:150]
                or f"Scénario du {today:%d/%m/%Y}")
        record = Simulation(
            company_id=company.id, name=name, as_of=today, horizon_days=horizon,
            spec=spec.model_dump(mode="json"), result=dict(result),
            created_by_id=actor.id if actor else None)
        db.session.add(record)
        commit_or_conflict()
        result.update({"id": str(record.id), "saved": True, "name": name})
    return result


# --------------------------------------------------------------------------- scénarios sauvegardés
def list_saved(company_id, page: int, per_page: int):
    stmt = (db.select(Simulation).where(Simulation.company_id == company_id)
            .order_by(Simulation.created_at.desc()))
    return db.paginate(stmt, page=page, per_page=per_page, max_per_page=100, error_out=False)


def get_saved_or_404(company_id, sim_id) -> Simulation:
    record = db.session.scalar(db.select(Simulation).where(
        Simulation.id == sim_id, Simulation.company_id == company_id))
    if record is None:
        raise ApiError("Scénario introuvable.", 404, "not_found")
    return record


def delete_saved(record: Simulation) -> None:
    db.session.delete(record)
    commit_or_conflict()