import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest

from app.extraction import llm_client
from app.extraction.settings import ExtractionSettings
from app.recommendation.agent import AgentTools, run_narration, run_plan
from app.recommendation.engine import FlowInfo, RecoInput
from app.simulation.engine import (
    COLLECT_INVOICE, CUSTOMER_DELAY, DEFER_RECURRING_FLOW, EXCEPTIONAL_EXPENSE, EXCEPTIONAL_INCOME,
    EXPENSE_INCREASE, PAY_INVOICE_NOW, SUPPLIER_DELAY, Action, ScenarioError, SimContext, compare, simulate,
)
from app.treasury.engine import FlowEvent, Thresholds
from tests.conftest import auth_header
from tests.test_module2 import make_user
from tests.test_module4 import d
from tests.test_module5 import FLOWS, add_invoice, find_invoice, scenario, set_balance

S = "/api/v1/simulations"
RC = "/api/v1/recommendations"
TODAY = date.today()


def day(n):
    return TODAY + timedelta(days=n)


# ------------------------------------------------------------------ helpers (moteur pur)
def inv(id_, direction, number, party, due, amount):
    return NS(id=id_, direction=direction, number=number, number_key=number.upper(), party_name=party,
              party_key=party.lower(), due_date=day(due), remaining=Decimal(str(amount)), currency="TND")


def make_ctx(opening="20000", invoices=(), horizon=30, thresholds=None):
    return SimContext(today=TODAY, horizon_days=horizon, opening=Decimal(opening),
                      thresholds=thresholds or Thresholds(), invoices={str(i.id): i for i in invoices},
                      currency="TND")


def base_events():
    return [
        FlowEvent(day(5), Decimal("-15000"), "PAYABLE", "ABC — F-1", "p1"),
        FlowEvent(day(7), Decimal("10000"), "RECEIVABLE", "Zeta — V-1", "r1"),
        FlowEvent(day(12), Decimal("-8000"), "RECURRING_OUT", "Salaires", "flow1"),
    ]


def base_invoices():
    return [inv("p1", "PAYABLE", "F-1", "ABC", 5, 15000), inv("r1", "RECEIVABLE", "V-1", "Zeta", 7, 10000)]


# ------------------------------------------------------------------ moteur de simulation
def test_customer_pays_15_days_late():
    ctx, events = make_ctx(invoices=base_invoices()), base_events()
    base = simulate(ctx, events, [])
    late = simulate(ctx, events, [Action(type=CUSTOMER_DELAY, party_key="zeta", delay_days=15)])
    assert base.summary["min_balance"] == Decimal("5000")
    assert late.summary["min_balance"] == Decimal("-3000")
    assert late.summary["first_negative_date"] == day(12)
    comparison = compare(base.summary, late.summary)
    assert comparison["verdict"] == "WORSENED" and comparison["min_balance_delta"] == Decimal("-8000")
    assert late.changes[0]["affected_flows"] == 1


def test_pay_invoice_now_moves_the_outflow_to_today():
    ctx, events = make_ctx(invoices=base_invoices()), base_events()
    base = simulate(ctx, events, [])
    paid = simulate(ctx, events, [Action(type=PAY_INVOICE_NOW, invoice_id="p1")])
    assert paid.summary["min_balance"] == Decimal("5000") and paid.summary["min_balance_date"] == TODAY
    assert paid.summary["closing_balance"] == base.summary["closing_balance"]


def test_collect_overdue_and_partial_collection():
    overdue = inv("r2", "RECEIVABLE", "V-2", "Delta", -10, 4000)   # échue : absente des flux de base
    ctx, events = make_ctx(invoices=base_invoices() + [overdue]), base_events()
    collected = simulate(ctx, events, [Action(type=COLLECT_INVOICE, invoice_id="r2", on_date=day(3))])
    assert collected.summary["min_balance"] == Decimal("9000")

    early = simulate(ctx, events, [Action(type=COLLECT_INVOICE, invoice_id="r1", amount=Decimal("4000"),
                                          on_date=day(2))])
    assert early.summary["min_balance"] == Decimal("7000")   # 4 000 encaissés tôt, 6 000 à l'échéance

    with pytest.raises(ScenarioError) as exc:
        simulate(ctx, events, [Action(type=COLLECT_INVOICE, invoice_id="r1", amount=Decimal("99999"))])
    assert exc.value.code == "invalid_amount"


def test_expense_increase_and_exceptional_flows():
    ctx, events = make_ctx(invoices=base_invoices()), base_events()
    more = simulate(ctx, events, [Action(type=EXPENSE_INCREASE, percent=Decimal("10"))])
    assert more.summary["closing_balance"] == Decimal("6200")
    assert more.changes[0]["amount"] == Decimal("800")

    shock = simulate(ctx, events, [Action(type=EXCEPTIONAL_EXPENSE, amount=Decimal("6000"), on_date=day(6))])
    assert shock.summary["min_balance"] == Decimal("-1000")
    assert shock.summary["first_negative_date"] == day(6) and shock.summary["status"] == "NEGATIVE"

    outside = simulate(ctx, events, [Action(type=EXCEPTIONAL_INCOME, amount=Decimal("100"), on_date=day(60))])
    assert outside.warnings and "Sans effet" in outside.warnings[0]


def test_negotiated_supplier_delay_and_deferred_expense():
    ctx, events = make_ctx(invoices=base_invoices()), base_events()
    delayed = simulate(ctx, events, [Action(type=SUPPLIER_DELAY, invoice_id="p1", delay_days=30)])
    assert delayed.summary["min_balance"] == Decimal("20000")
    assert delayed.summary["closing_balance"] == Decimal("22000")

    partial = simulate(ctx, events, [Action(type=SUPPLIER_DELAY, invoice_id="p1", delay_days=10,
                                            amount=Decimal("5000"))])
    assert partial.summary["min_balance"] == Decimal("7000")

    deferred = simulate(ctx, events, [Action(type=DEFER_RECURRING_FLOW, flow_id="flow1", delay_days=30,
                                             first_only=True)])
    assert deferred.summary["closing_balance"] == Decimal("15000")


def test_scenario_errors_are_explicit():
    ctx, events = make_ctx(invoices=base_invoices()), base_events()

    def code(action):
        with pytest.raises(ScenarioError) as exc:
            simulate(ctx, events, [action])
        return exc.value.code

    assert code(Action(type=COLLECT_INVOICE, invoice_id="p1")) == "direction_mismatch"
    assert code(Action(type=COLLECT_INVOICE, invoice_id="zzz")) == "invoice_not_found"
    assert code(Action(type=COLLECT_INVOICE, invoice_id="r1", on_date=day(-1))) == "invalid_date"
    assert code(Action(type=CUSTOMER_DELAY, party_key="zeta")) == "invalid_days"
    assert code(Action(type="NIMPORTE")) == "unknown_action"


# ------------------------------------------------------------------ agent de recommandation (sans base)
def reco(opening, events, invoices=(), flows=(), risks=(), known=True, thresholds=None):
    ctx = make_ctx(opening=opening, invoices=invoices, thresholds=thresholds)
    inp = RecoInput(ctx=ctx, events=events, flows=list(flows), risks=list(risks), reference="BASE",
                    stress_delay_days=0, balance_known=known)
    return run_plan(inp, AgentTools(simulate=lambda actions: simulate(ctx, events, actions)))


def test_agent_builds_a_simulated_plan_that_resolves_the_deficit():
    overdue = inv("r2", "RECEIVABLE", "V-2", "Delta", -10, 4000)
    result = reco("8000", base_events(), base_invoices() + [overdue])
    assert result["outcome"] == "RESOLVED"
    plan = result["plan"]
    assert plan["resolved"] and plan["after"]["min_balance"] >= 0 and len(plan["keys"]) >= 2
    assert Decimal(result["diagnosis"]["needed"]) == Decimal("7000")

    kinds = {r["kind"] for r in result["recommendations"]}
    assert {"COLLECT", "SUPPLIER_DELAY"} <= kinds
    for rec in result["recommendations"]:
        if rec["simulated"]:
            assert rec["simulation"]["improvement"] > 0   # chaque proposition améliore réellement le solde
    assert result["recommendations"][0]["in_plan"] is True


def test_agent_defers_only_non_essential_expenses():
    flows = [FlowInfo("flow2", "Abonnement logiciel", "OUTFLOW", Decimal(3000), None, "MONTHLY"),
             FlowInfo("flow1", "Salaires", "OUTFLOW", Decimal(5000), None, "MONTHLY")]
    events = [FlowEvent(day(3), Decimal("-5000"), "RECURRING_OUT", "Salaires", "flow1"),
              FlowEvent(day(4), Decimal("-3000"), "RECURRING_OUT", "Abonnement logiciel", "flow2")]
    result = reco("6500", events, flows=flows)
    assert result["outcome"] == "RESOLVED"
    kinds = {r["key"] for r in result["recommendations"]}
    assert "DEFER_EXPENSE:flow2" in kinds and "DEFER_EXPENSE:flow1" not in kinds


def test_agent_no_solution_suggests_financing_only():
    flows = [FlowInfo("flow1", "Salaires", "OUTFLOW", Decimal(5000), None, "MONTHLY")]
    events = [FlowEvent(day(3), Decimal("-5000"), "RECURRING_OUT", "Salaires", "flow1")]
    result = reco("1000", events, flows=flows)
    assert result["outcome"] == "NO_SOLUTION" and result["plan"] is None
    assert [r["kind"] for r in result["recommendations"]] == ["FINANCING"]
    assert result["recommendations"][0]["simulated"] is False


def test_agent_no_action_no_data_and_advice():
    healthy = reco("20000", base_events(), base_invoices())
    assert healthy["outcome"] == "NO_ACTION" and healthy["recommendations"] == []
    assert reco("0", base_events(), base_invoices(), known=False)["outcome"] == "NO_DATA"

    risk = {"type": "RECEIVABLE_CONCENTRATION", "severity": "HIGH", "fingerprint": "RECEIVABLE_CONCENTRATION",
            "title": "Concentration", "message": "Zeta représente 80,0 % des créances.", "metrics": {}}
    advice = reco("20000", base_events(), base_invoices(), risks=[risk])
    assert advice["outcome"] == "NO_ACTION"
    assert advice["recommendations"][0]["kind"] == "ADVICE" and advice["recommendations"][0]["simulated"] is False


# ------------------------------------------------------------------ narration LLM (anti-hallucination)
def narration_facts():
    return {"situation": {"currency": "TND"}, "plan": {"min_balance_before": "-7000.000"},
            "recommendations": [{"ref": "R1", "type": "COLLECT", "title": "Encaisser V-2",
                                 "facts": {"amount": "4000.000"},
                                 "result": {"min_balance_before": "-7000.000", "min_balance_after": "-3000.000",
                                            "resolves_deficit": False}}]}


def test_narration_keeps_texts_that_match_the_facts(monkeypatch):
    monkeypatch.setattr(llm_client, "chat_json", lambda *a, **k: {
        "summary": "Une action est proposée.",
        "explanations": [{"ref": "R1", "text": "Encaisser 4 000,000 TND ferait passer le solde de -7 000,000 à -3 000,000."}]})
    result = run_narration(narration_facts(), ExtractionSettings(ollama_enabled=True))
    assert result["llm_used"] is True and result["explanations"][0]["ref"] == "R1"
    assert result["summary"]


def test_narration_rejects_invented_numbers(monkeypatch):
    monkeypatch.setattr(llm_client, "chat_json", lambda *a, **k: {
        "summary": "Résumé.", "explanations": [{"ref": "R1", "text": "Encaisser 9 999,000 TND."}]})
    result = run_narration(narration_facts(), ExtractionSettings(ollama_enabled=True))
    assert result["explanations"] == [] and any("rejetée" in w for w in result["warnings"])


def test_narration_without_llm_does_nothing():
    result = run_narration(narration_facts(), ExtractionSettings(ollama_enabled=False))
    assert result["llm_used"] is False and result["explanations"] == []


# ------------------------------------------------------------------ API : simulations
def post_sim(client, h, *actions, **extra):
    return client.post(S, headers=h, json={"actions": list(actions), **extra})


def test_scenario_catalog(client, register):
    h = auth_header(register()["access_token"])
    items = client.get(f"{S}/scenario-types", headers=h).get_json()["items"]
    assert len(items) == 8 and {i["type"] for i in items} >= {"CUSTOMER_DELAY", "SUPPLIER_DELAY"}


def test_main_customer_pays_15_days_late_via_api(client, register, app):
    _, h = scenario(client, register, app)
    resp = post_sim(client, h, {"type": "CUSTOMER_DELAY", "delay_days": 15})
    assert resp.status_code == 200, resp.get_json()
    result = resp.get_json()["simulation"]
    assert any("Societe Zeta" in n["info"] for n in result["notes"])
    assert float(result["before"]["min_balance"]) == 5000.0
    assert float(result["after"]["min_balance"]) == -3000.0
    assert result["after"]["status"] == "NEGATIVE" and result["after"]["first_negative_date"] == d(12)
    assert result["comparison"]["verdict"] == "WORSENED" and result["saved"] is False
    assert result["impact"]
    row = next(r for r in result["timeline"] if r["date"] == d(12))
    assert float(row["before"]) == 7000.0 and float(row["after"]) == -3000.0


def test_other_scenarios_via_api(client, register, app):
    token, h = scenario(client, register, app)
    add_invoice(app, client, token, "r2", doc_type="CUSTOMER_INVOICE", number="V-2", party="Societe Delta",
                ht=4000.0, tax=0.0, ttc=4000.0, due_date=d(-3))

    pay = post_sim(client, h, {"type": "PAY_INVOICE_NOW", "invoice_id": find_invoice(client, h, "F-1")["id"]})
    result = pay.get_json()["simulation"]
    assert result["after"]["min_balance_date"] == date.today().isoformat()
    assert result["changes"][0]["affected_flows"] == 1

    collect = post_sim(client, h, {"type": "COLLECT_INVOICE", "on_date": d(2),
                                   "invoice_id": find_invoice(client, h, "V-2")["id"]})
    assert float(collect.get_json()["simulation"]["after"]["min_balance"]) == 9000.0

    increase = post_sim(client, h, {"type": "EXPENSE_INCREASE", "percent": 10}).get_json()["simulation"]
    assert float(increase["comparison"]["closing_balance_delta"]) == -800.0

    shock = post_sim(client, h, {"type": "EXCEPTIONAL_EXPENSE", "amount": 6000, "on_date": d(6),
                                 "label": "Réparation serveur"}).get_json()["simulation"]
    assert shock["after"]["status"] == "NEGATIVE" and shock["after"]["first_negative_date"] == d(6)

    combo = post_sim(client, h, {"type": "SUPPLIER_DELAY", "delay_days": 30,
                                 "invoice_id": find_invoice(client, h, "F-1")["id"]},
                     {"type": "EXPENSE_INCREASE", "percent": 10}).get_json()["simulation"]
    assert len(combo["changes"]) == 2 and combo["comparison"]["verdict"] == "IMPROVED"


def test_save_list_delete_and_roles(client, register, app):
    admin, h = scenario(client, register, app)
    director = auth_header(make_user(client, admin, "dir@abc.tn", "DIRECTOR"))

    assert post_sim(client, director, {"type": "CUSTOMER_DELAY", "delay_days": 5}).status_code == 200
    saved = post_sim(client, h, {"type": "CUSTOMER_DELAY", "delay_days": 15}, save=True, name="Retard client")
    assert saved.status_code == 201
    sim_id = saved.get_json()["simulation"]["id"]
    assert saved.get_json()["simulation"]["saved"] is True

    listing = client.get(S, headers=director).get_json()
    assert listing["total"] == 1 and listing["items"][0]["name"] == "Retard client"
    assert listing["items"][0]["verdict"] == "WORSENED"
    detail = client.get(f"{S}/{sim_id}", headers=director).get_json()["simulation"]
    assert detail["result"]["id"] == sim_id and detail["spec"]["actions"][0]["delay_days"] == 15

    assert client.delete(f"{S}/{sim_id}", headers=director).status_code == 403   # pas le sien
    assert client.delete(f"{S}/{sim_id}", headers=h).status_code == 204
    assert client.get(f"{S}/{sim_id}", headers=h).status_code == 404


def test_simulation_validation_and_isolation(client, register, app):
    _, ha = scenario(client, register, app)
    b = register(email="b@b.tn", company="Entreprise B")
    hb = auth_header(b["access_token"])

    assert client.post(S, headers=ha, json={"actions": []}).status_code == 422
    assert post_sim(client, ha, {"type": "CUSTOMER_DELAY"}).status_code == 422            # delay_days requis
    assert post_sim(client, ha, {"type": "CUSTOMER_DELAY", "delay_days": 5, "x": 1}).status_code == 422
    assert post_sim(client, ha, {"type": "SUPPLIER_DELAY", "delay_days": 5}).status_code == 422
    assert post_sim(client, ha, {"type": "COLLECT_INVOICE", "invoice_id": str(uuid.uuid4())}).status_code == 404
    supplier = client.get("/api/v1/parties?kind=SUPPLIER", headers=ha).get_json()["items"][0]
    wrong_kind = post_sim(client, ha, {"type": "CUSTOMER_DELAY", "delay_days": 5, "party_id": supplier["id"]})
    assert wrong_kind.status_code == 422
    past = post_sim(client, ha, {"type": "COLLECT_INVOICE", "on_date": d(-2),
                                 "invoice_id": find_invoice(client, ha, "V-1")["id"]})
    assert past.status_code == 422 and past.get_json()["error"]["code"] == "invalid_date"

    # l'entreprise B ne peut pas utiliser les factures de A et n'a aucune créance
    foreign = post_sim(client, hb, {"type": "COLLECT_INVOICE", "invoice_id": find_invoice(client, ha, "V-1")["id"]})
    assert foreign.status_code == 404
    assert post_sim(client, hb, {"type": "CUSTOMER_DELAY", "delay_days": 5}).status_code == 422
    saved = post_sim(client, ha, {"type": "CUSTOMER_DELAY", "delay_days": 5}, save=True).get_json()["simulation"]
    assert client.get(f"{S}/{saved['id']}", headers=hb).status_code == 404
    assert client.get(S, headers=hb).get_json()["total"] == 0
    assert client.post(S, json={"actions": []}).status_code == 401


# ------------------------------------------------------------------ API : recommandations
def deficit_setup(client, register, app, email="admin@abc.tn", company="ABC Informatique"):
    """8 000 en caisse ; dette 15 000 à J+5 ; créance 10 000 à J+7 ; créance échue 4 000 ; salaires 8 000 à J+12."""
    admin = register(email=email, company=company)
    token, h = admin["access_token"], auth_header(admin["access_token"])
    set_balance(client, h, 8000)
    add_invoice(app, client, token, "p1", number="F-1", party="Fournisseur ABC",
                ht=15000.0, tax=0.0, ttc=15000.0, due_date=d(5))
    add_invoice(app, client, token, "r1", doc_type="CUSTOMER_INVOICE", number="V-1", party="Societe Zeta",
                ht=10000.0, tax=0.0, ttc=10000.0, due_date=d(7))
    add_invoice(app, client, token, "r2", doc_type="CUSTOMER_INVOICE", number="V-2", party="Societe Delta",
                ht=4000.0, tax=0.0, ttc=4000.0, due_date=d(-3))
    resp = client.post(FLOWS, headers=h, json={
        "label": "Salaires", "direction": "OUTFLOW", "amount": 8000,
        "frequency": "MONTHLY", "start_date": d(12)})
    assert resp.status_code == 201, resp.get_json()
    return admin, h


def generate(client, h, **body):
    resp = client.post(f"{RC}/generate", headers=h, json=body) if body else client.post(f"{RC}/generate", headers=h)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["run"]


def test_generate_builds_a_simulated_plan(client, register, app):
    _, h = deficit_setup(client, register, app)
    run = generate(client, h)

    assert run["outcome"] == "RESOLVED" and run["reference"] == "BASE"
    assert run["situation"]["needed"] == "7000.000" and run["situation"]["trouble_date"] == d(5)
    plan = run["plan"]
    assert plan["resolved"] is True and len(plan["keys"]) >= 2
    assert float(plan["after"]["min_balance"]) >= 0 and float(plan["before"]["min_balance"]) == -7000.0

    items = run["items"]
    kinds = {i["kind"] for i in items}
    assert {"COLLECT", "SUPPLIER_DELAY", "ADVICE"} <= kinds
    assert not any(i["key"].startswith("DEFER_EXPENSE") for i in items)   # les salaires sont essentiels
    for item in items:
        if item["simulated"]:
            assert float(item["simulation"]["improvement"]) > 0          # chaque action améliore le solde
            assert item["status"] == "PROPOSED"
        else:
            assert item["simulation"] is None and item["in_plan"] is False

    overdue = next(i for i in items if i["key"].startswith("COLLECT") and i["facts"]["excluded_from_forecast"])
    assert "n'est pas comptée" in overdue["rationale"]
    assert items[0]["in_plan"] is True and items[0]["priority"] == 1
    assert client.get(f"{RC}/runs/latest", headers=h).get_json()["run"]["id"] == run["id"]


def test_recommended_actions_can_be_replayed_in_the_simulator(client, register, app):
    _, h = deficit_setup(client, register, app)
    item = next(i for i in generate(client, h)["items"] if i["kind"] == "COLLECT")
    replay = client.post(S, headers=h, json={"actions": item["actions"]})
    assert replay.status_code == 200, replay.get_json()
    simulation = replay.get_json()["simulation"]
    assert simulation["comparison"]["verdict"] == "IMPROVED"
    assert simulation["after"]["min_balance"] == item["simulation"]["after"]["min_balance"]


def test_decisions_and_supersession(client, register, app):
    _, h = deficit_setup(client, register, app)
    run = generate(client, h)
    first, second = run["items"][0], run["items"][1]

    accepted = client.post(f"{RC}/{first['id']}/accept", headers=h, json={"note": "Je relance le client"})
    assert accepted.status_code == 200 and accepted.get_json()["recommendation"]["status"] == "ACCEPTED"
    assert accepted.get_json()["recommendation"]["decision_note"] == "Je relance le client"
    assert client.post(f"{RC}/{first['id']}/reject", headers=h).status_code == 409   # déjà décidée
    rejected = client.post(f"{RC}/{second['id']}/reject", headers=h)
    assert rejected.get_json()["recommendation"]["status"] == "REJECTED"

    # accepter ne modifie aucune donnée financière
    forecast = client.get("/api/v1/treasury/forecast", headers=h).get_json()
    assert float(forecast["summary"]["min_balance"]) == -7000.0

    second_run = generate(client, h)
    superseded = client.get(f"{RC}?status=SUPERSEDED", headers=h).get_json()
    assert superseded["total"] == len(run["items"]) - 2          # seules les propositions non traitées
    assert client.get(f"{RC}/{first['id']}", headers=h).get_json()["recommendation"]["status"] == "ACCEPTED"
    active = client.get(f"{RC}?active=true&run_id={second_run['id']}", headers=h).get_json()
    assert active["total"] == len(second_run["items"])
    assert client.get(f"{RC}/runs", headers=h).get_json()["total"] == 2
    assert client.get(f"{RC}?status=NIMPORTE", headers=h).status_code == 422


def test_stress_reference_when_only_late_payments_cause_the_problem(client, register, app):
    admin = register()
    token, h = admin["access_token"], auth_header(admin["access_token"])
    set_balance(client, h, 10000)
    add_invoice(app, client, token, "p1", number="F-1", party="Fournisseur ABC",
                ht=12000.0, tax=0.0, ttc=12000.0, due_date=d(10))
    add_invoice(app, client, token, "r1", doc_type="CUSTOMER_INVOICE", number="V-1", party="Societe Zeta",
                ht=10000.0, tax=0.0, ttc=10000.0, due_date=d(5))

    run = generate(client, h)
    assert run["reference"] == "STRESS" and run["situation"]["stress_delay_days"] == 15
    assert run["outcome"] == "RESOLVED" and run["plan"]["resolved"] is True
    assert float(run["plan"]["before"]["min_balance"]) == -2000.0
    assert any("15 jour(s) de retard" in i["rationale"] for i in run["items"] if i["simulated"])


def test_no_action_and_no_data_outcomes(client, register):
    h = auth_header(register()["access_token"])
    unknown = generate(client, h)
    assert unknown["outcome"] == "NO_DATA" and unknown["items"] == []

    set_balance(client, h, 50000)
    healthy = generate(client, h)
    assert healthy["outcome"] == "NO_ACTION" and healthy["plan"] is None and healthy["items"] == []


def test_no_solution_proposes_unsimulated_financing(client, register, app):
    admin = register()
    token, h = admin["access_token"], auth_header(admin["access_token"])
    set_balance(client, h, 1000)
    client.post(FLOWS, headers=h, json={"label": "Salaires", "direction": "OUTFLOW", "amount": 5000,
                                        "frequency": "MONTHLY", "start_date": d(3)})
    run = generate(client, h)
    assert run["outcome"] == "NO_SOLUTION" and run["plan"] is None
    assert [i["kind"] for i in run["items"]] == ["FINANCING"]
    assert run["items"][0]["simulated"] is False and run["items"][0]["actions"] == []


# ------------------------------------------------------------------ API : justification (agent narrateur)
def test_explain_endpoint_without_llm(client, register, app):
    _, h = deficit_setup(client, register, app)
    run = generate(client, h)
    resp = client.post(f"{RC}/runs/{run['id']}/explain", headers=h)
    assert resp.status_code == 202, resp.get_json()
    explained = resp.get_json()["run"]
    assert explained["explanation_status"] == "DONE" and explained["explanation"]["llm_used"] is False
    assert all(i["llm_explanation"] is None for i in explained["items"])   # le texte par règles reste affiché

    with_flag = generate(client, h, explain=True)
    assert with_flag["explanation_status"] == "DONE"
    assert client.post(f"{RC}/generate", headers=h, json={"inconnu": 1}).status_code == 422


def test_llm_justification_is_stored_only_when_numbers_match(client, register, app, monkeypatch):
    _, h = deficit_setup(client, register, app)
    app.config["OLLAMA_ENABLED"] = True
    monkeypatch.setattr(llm_client, "chat_json", lambda *a, **k: {
        "summary": "Un plan de trois actions est proposé.",
        "explanations": [
            {"ref": "R1", "text": "Cette action améliore le solde minimum prévu."},
            {"ref": "R2", "text": "Un montant inventé de 123 456,000 TND est évoqué."}]})
    run = generate(client, h, explain=True)
    assert run["explanation"]["llm_used"] is True
    assert run["explanation"]["summary"]
    assert run["items"][0]["llm_explanation"] == "Cette action améliore le solde minimum prévu."
    assert run["items"][1]["llm_explanation"] is None                   # rejetée : chiffre absent des faits
    assert any("rejetée" in w for w in run["explanation"]["warnings"])


# ------------------------------------------------------------------ droits et isolation
def test_recommendation_permissions_and_isolation(client, register, app):
    a, ha = deficit_setup(client, register, app, email="a@a.tn", company="Entreprise A")
    b = register(email="b@b.tn", company="Entreprise B")
    hb = auth_header(b["access_token"])
    director = auth_header(make_user(client, a["access_token"], "dir@a.tn", "DIRECTOR"))

    run = generate(client, ha)
    item_id = run["items"][0]["id"]

    assert client.get(RC, headers=director).status_code == 200
    assert client.get(f"{RC}/runs/latest", headers=director).status_code == 200
    assert client.post(f"{RC}/generate", headers=director).status_code == 403
    assert client.post(f"{RC}/{item_id}/accept", headers=director).status_code == 403
    assert client.post(f"{RC}/{item_id}/reject", headers=director).status_code == 403
    assert client.post(f"{RC}/runs/{run['id']}/explain", headers=director).status_code == 403

    assert client.get(RC, headers=hb).get_json()["total"] == 0
    assert client.get(f"{RC}/{item_id}", headers=hb).status_code == 404
    assert client.post(f"{RC}/{item_id}/accept", headers=hb).status_code == 404
    assert client.get(f"{RC}/runs/{run['id']}", headers=hb).status_code == 404
    assert client.post(f"{RC}/runs/{run['id']}/explain", headers=hb).status_code == 404
    assert client.get(f"{RC}/runs/latest", headers=hb).status_code == 404
    assert client.get(f"{RC}/runs", headers=hb).get_json()["total"] == 0
    assert client.get(RC).status_code == 401