import uuid
from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.extraction import llm_client
from app.extraction.errors import LlmError
from app.extraction.settings import ExtractionSettings
from app.models.risk import RiskAssessment
from app.risk.agent import AgentTools, run_agent
from app.risk.detectors import overall_level, risk_score, run_detectors
from app.risk.types import CustomerHistory, RiskInput
from app.services.forecast_service import OpenInvoice
from app.treasury.engine import FlowEvent, Thresholds, build_timeline, jsonable, summarize
from tests.conftest import auth_header
from tests.test_module2 import make_user
from tests.test_module5 import add_invoice, scenario, set_balance
from tests.test_module4 import d

R = "/api/v1/risks"
TODAY = date.today()


# ------------------------------------------------------------------ helpers (moteur pur)
def ev(day, amount, label="Flux"):
    kind = "PAYABLE" if amount < 0 else "RECEIVABLE"
    return FlowEvent(TODAY + timedelta(days=day), Decimal(str(amount)), kind, label)


def inv(direction, number, party, due, amount):
    return OpenInvoice(uuid.uuid4(), direction, number, number.replace("-", "").upper(), party,
                       party.lower(), TODAY + timedelta(days=due), Decimal(str(amount)), "TND")


def outflow(offset, amount, category=None):
    return (TODAY - timedelta(days=offset), Decimal(str(-amount)), category)


def make_input(balance="20000", events=(), invoices=(), horizon=30, thresholds=None, known=True,
               stress_events=None, **extra):
    thresholds = thresholds or Thresholds()
    amount = Decimal(balance)
    timeline = build_timeline(amount, TODAY, horizon, list(events))
    base = summarize(amount, timeline, TODAY, horizon, thresholds)
    stress = None
    if stress_events is not None:
        stress = summarize(amount, build_timeline(amount, TODAY, horizon, list(stress_events)),
                           TODAY, horizon, thresholds)
    return RiskInput(today=TODAY, currency="TND", horizon_days=horizon, balance=amount,
                     balance_known=known, thresholds=thresholds, overdue_alert_days=3,
                     invoices=list(invoices), timeline=timeline, base=base, stress=stress,
                     stress_delay_days=15, **extra)


def of_type(risks, risk_type):
    return [r for r in risks if r.type == risk_type]


# ------------------------------------------------------------------ règles pures
def test_liquidity_shortage_follows_the_specification():
    inp = make_input(balance="2000", events=[ev(15, -8000, "Facture ABC")])
    risk = of_type(run_detectors(inp), "LIQUIDITY_SHORTAGE")[0]
    assert risk.severity == "HIGH"
    assert risk.metrics["risk_gap"] == Decimal("6000")
    assert risk.metrics["required_payments"] == Decimal("8000")
    assert risk.metrics["first_negative_date"] == TODAY + timedelta(days=15)
    assert risk.evidence[0]["label"] == "Facture ABC"


def test_balance_below_thresholds():
    events = [ev(5, -15000, "Fournisseur"), ev(7, 10000, "Client")]
    medium = make_input(events=events, thresholds=Thresholds(low=Decimal(6000), critical=Decimal(1000)))
    high = make_input(events=events, thresholds=Thresholds(low=Decimal(6000), critical=Decimal(5500)))
    assert of_type(run_detectors(medium), "BALANCE_BELOW_THRESHOLD")[0].severity == "MEDIUM"
    assert of_type(run_detectors(high), "BALANCE_BELOW_THRESHOLD")[0].severity == "HIGH"
    assert not of_type(run_detectors(medium), "LIQUIDITY_SHORTAGE")


def test_stress_scenario_when_customers_pay_late():
    receivable = inv("RECEIVABLE", "V-1", "Zeta", 5, 10000)
    inp = make_input(
        balance="8000",
        events=[ev(5, 10000, "Zeta"), ev(10, -10000, "Fournisseur")],
        stress_events=[ev(20, 10000, "Zeta"), ev(10, -10000, "Fournisseur")],
        invoices=[receivable],
    )
    risks = run_detectors(inp)
    stress = of_type(risks, "LIQUIDITY_STRESS")[0]
    assert stress.severity == "MEDIUM"
    assert stress.metrics["risk_gap"] == Decimal("2000")
    assert not of_type(risks, "LIQUIDITY_SHORTAGE")


def test_balance_dependent_risks_are_skipped_without_a_known_balance():
    inp = make_input(balance="0", known=False, events=[ev(3, -9000)])
    assert run_detectors(inp) == []


def test_overdue_receivables_severity_and_grace_period():
    invoices = [inv("RECEIVABLE", "V-1", "Zeta", -70, 3000), inv("RECEIVABLE", "V-2", "Delta", -35, 1000),
                inv("RECEIVABLE", "V-3", "Omega", -2, 500), inv("RECEIVABLE", "V-4", "Sigma", 10, 800)]
    risks = of_type(run_detectors(make_input(invoices=invoices)), "OVERDUE_RECEIVABLE")
    assert {r.fingerprint: r.severity for r in risks} == {
        "OVERDUE_RECEIVABLE:zeta": "HIGH", "OVERDUE_RECEIVABLE:delta": "MEDIUM"}


def test_customer_payment_delay_model():
    histories = [CustomerHistory("zeta", "Zeta", (20, 25, 18, 22)),
                 CustomerHistory("delta", "Delta", (30,)),             # échantillon trop petit
                 CustomerHistory("omega", "Omega", (0, 1, 2, 1))]      # bon payeur
    invoices = [inv("RECEIVABLE", "V-1", "Zeta", 10, 5000), inv("RECEIVABLE", "V-2", "Delta", 10, 100),
                inv("RECEIVABLE", "V-3", "Omega", 10, 100)]
    risks = of_type(run_detectors(make_input(invoices=invoices, histories=histories)), "CUSTOMER_PAYS_LATE")
    assert len(risks) == 1 and risks[0].fingerprint == "CUSTOMER_PAYS_LATE:zeta"
    assert risks[0].severity == "MEDIUM" and risks[0].metrics["typical_delay_days"] == 21


def test_receivable_concentration():
    def concentration(*amounts):
        names = ["Zeta", "Delta", "Omega"]
        invoices = [inv("RECEIVABLE", f"V-{i}", names[i], 10, a) for i, a in enumerate(amounts)]
        return of_type(run_detectors(make_input(invoices=invoices)), "RECEIVABLE_CONCENTRATION")

    assert concentration(8000, 2000)[0].severity == "HIGH"
    assert concentration(5000, 5000)[0].severity == "MEDIUM"
    assert concentration(3000, 3000, 3000) == []


def test_simultaneous_supplier_invoices():
    payables = [inv("PAYABLE", "F-1", "A", 3, 4000), inv("PAYABLE", "F-2", "B", 5, 4000),
                inv("PAYABLE", "F-3", "C", 6, 3000)]
    events = [ev(3, -4000), ev(5, -4000), ev(6, -3000)]
    risk = of_type(run_detectors(make_input(balance="10000", events=events, invoices=payables)),
                   "PAYABLES_CLUSTER")[0]
    assert risk.severity == "HIGH" and risk.metrics["invoice_count"] == 3
    rich = make_input(balance="30000", events=events, invoices=payables)
    assert of_type(run_detectors(rich), "PAYABLES_CLUSTER") == []


def test_unusual_expense_increase_needs_history():
    rows = [outflow(30 * k + 10, 1000, "Loyer") for k in range(1, 7)] + [outflow(5, 3000, "Achats")]
    long_history = make_input(tx_rows=rows, first_tx_date=TODAY - timedelta(days=210))
    risk = of_type(run_detectors(long_history), "EXPENSE_SURGE")[0]
    assert risk.severity == "HIGH" and risk.evidence[0]["category"] == "Achats"

    short_history = make_input(tx_rows=rows, first_tx_date=TODAY - timedelta(days=60))
    assert of_type(run_detectors(short_history), "EXPENSE_SURGE") == []


def test_progressive_liquidity_decline_and_runway():
    rows = [outflow(7 * w + 2, 500) for w in range(8)]
    first = TODAY - timedelta(days=56)
    tight = of_type(run_detectors(make_input(balance="1000", tx_rows=rows, first_tx_date=first)),
                    "LIQUIDITY_DECLINE")[0]
    assert tight.severity == "HIGH" and tight.metrics["runway_days"] == 14
    comfortable = of_type(run_detectors(make_input(balance="20000", tx_rows=rows, first_tx_date=first)),
                          "LIQUIDITY_DECLINE")[0]
    assert comfortable.severity == "LOW" and comfortable.metrics["negative_weeks_streak"] == 8


def test_forecast_deviation_only_flags_shortfalls():
    def deviation(actual):
        return {"assessment_id": "x", "as_of": TODAY - timedelta(days=8),
                "target_date": TODAY - timedelta(days=1), "horizon_days": 7,
                "predicted": Decimal(10000), "actual": Decimal(actual), "opening": Decimal(12000)}

    flagged = of_type(run_detectors(make_input(deviation=deviation(5000))), "FORECAST_DEVIATION")
    assert flagged[0].severity == "HIGH"
    assert of_type(run_detectors(make_input(deviation=deviation(9000))), "FORECAST_DEVIATION") == []
    assert of_type(run_detectors(make_input(deviation=deviation(15000))), "FORECAST_DEVIATION") == []


def test_overall_level_and_score():
    assert overall_level([]) == "OK" and risk_score([]) == 0
    risks = run_detectors(make_input(balance="2000", events=[ev(15, -8000)]))
    assert overall_level(risks) == "HIGH" and risk_score(risks) == 30


# ------------------------------------------------------------------ agent (sans base de données)
def agent_inputs():
    risks = jsonable(run_detectors(make_input(balance="2000", events=[ev(15, -8000, "Facture ABC")])))
    context = {"as_of": TODAY.isoformat(), "currency": "TND", "horizon_days": 30,
               "balance_known": True, "balance": "2000.000"}
    return risks, context, AgentTools(lambda: [], lambda: [])


def test_agent_without_llm_uses_rules():
    risks, context, tools = agent_inputs()
    result = run_agent(risks, context, tools, ExtractionSettings(ollama_enabled=False))
    assert result["llm_used"] is False
    assert result["explanations"][0]["fingerprint"] == "LIQUIDITY_SHORTAGE"
    assert result["explanations"][0]["source"] == "rules"
    assert "1 risque" in result["summary"]


def test_agent_accepts_llm_text_that_matches_the_facts(monkeypatch):
    risks, context, tools = agent_inputs()
    monkeypatch.setattr(llm_client, "chat_json", lambda *a, **k: {
        "summary": "Un risque élevé de déficit de trésorerie.",
        "explanations": [{"fingerprint": "LIQUIDITY_SHORTAGE",
                          "text": "Il manque 6 000,000 TND avant le règlement de 8 000,000 TND."}]})
    result = run_agent(risks, context, tools, ExtractionSettings(ollama_enabled=True))
    assert result["llm_used"] is True
    assert result["explanations"][0]["source"] == "llm"


def test_agent_rejects_invented_numbers(monkeypatch):
    risks, context, tools = agent_inputs()
    monkeypatch.setattr(llm_client, "chat_json", lambda *a, **k: {
        "summary": "Déficit.",
        "explanations": [{"fingerprint": "LIQUIDITY_SHORTAGE", "text": "Il manque 9 999,000 TND."}]})
    result = run_agent(risks, context, tools, ExtractionSettings(ollama_enabled=True))
    assert result["explanations"][0]["source"] == "rules"
    assert any("rejetée" in w for w in result["warnings"])


def test_agent_survives_llm_failure(monkeypatch):
    risks, context, tools = agent_inputs()

    def broken(*args, **kwargs):
        raise LlmError("Ollama éteint")

    monkeypatch.setattr(llm_client, "chat_json", broken)
    result = run_agent(risks, context, tools, ExtractionSettings(ollama_enabled=True))
    assert result["llm_used"] is False
    assert result["explanations"][0]["source"] == "rules"


# ------------------------------------------------------------------ API : analyse et alertes
def shortage_setup(client, register, app, email="admin@abc.tn", company="ABC Informatique"):
    admin = register(email=email, company=company)
    token, h = admin["access_token"], auth_header(admin["access_token"])
    set_balance(client, h, 2000)
    add_invoice(app, client, token, "p1", number="F-1", party="ABC Informatique",
                ht=8000.0, tax=0.0, ttc=8000.0, due_date=d(15))
    return admin, h


def test_analyze_detects_a_cash_shortage(client, register, app):
    _, h = shortage_setup(client, register, app)
    resp = client.post(f"{R}/analyze", headers=h)
    assert resp.status_code == 201, resp.get_json()
    assessment = resp.get_json()["assessment"]
    assert assessment["level"] == "HIGH" and assessment["balance_known"] is True
    risk = next(r for r in assessment["risks"] if r["type"] == "LIQUIDITY_SHORTAGE")
    assert risk["metrics"]["risk_gap"] == "6000.000"
    assert risk["metrics"]["required_payments"] == "8000.000"
    assert risk["evidence"][0]["amount"] == "8000.000"

    alerts = client.get(f"{R}?active=true", headers=h).get_json()
    assert alerts["total"] == 1 and alerts["items"][0]["severity"] == "HIGH"
    summary = client.get(f"{R}/summary", headers=h).get_json()
    assert summary["active_alerts"]["HIGH"] == 1 and summary["level"] == "HIGH"
    assert client.get(f"{R}/assessments/latest", headers=h).status_code == 200


def test_analyze_uses_company_thresholds_and_stress(client, register, app):
    _, h = scenario(client, register, app)  # 20 000 en caisse, dette 15 000, créance 10 000, salaires 8 000
    patched = client.patch("/api/v1/company/settings", headers=h,
                           json={"low_balance_threshold": 6000, "critical_balance_threshold": 1000})
    assert patched.status_code == 200
    assessment = client.post(f"{R}/analyze", headers=h).get_json()["assessment"]
    assert {r["type"] for r in assessment["risks"]} == {"BALANCE_BELOW_THRESHOLD", "LIQUIDITY_STRESS"}
    assert assessment["level"] == "MEDIUM" and assessment["score"] == 24
    assert assessment["stress_delay_days"] == 15


def test_unknown_balance_is_reported_not_guessed(client, register):
    h = auth_header(register()["access_token"])
    assessment = client.post(f"{R}/analyze", headers=h).get_json()["assessment"]
    assert assessment["balance_known"] is False and assessment["level"] == "OK"
    assert "BALANCE_RISKS_SKIPPED" in {w["code"] for w in assessment["warnings"]}


def test_alert_lifecycle(client, register, app):
    _, h = shortage_setup(client, register, app)
    client.post(f"{R}/analyze", headers=h)
    alert = client.get(f"{R}?active=true", headers=h).get_json()["items"][0]

    ack = client.post(f"{R}/{alert['id']}/acknowledge", headers=h, json={"note": "Je m'en occupe"})
    assert ack.status_code == 200 and ack.get_json()["alert"]["status"] == "ACKNOWLEDGED"
    assert client.post(f"{R}/{alert['id']}/acknowledge", headers=h).status_code == 409

    client.post(f"{R}/analyze", headers=h)  # même gravité : l'alerte reste prise en compte
    assert client.get(f"{R}/{alert['id']}", headers=h).get_json()["alert"]["status"] == "ACKNOWLEDGED"

    set_balance(client, h, 20000)  # la situation s'améliore : résolution automatique
    client.post(f"{R}/analyze", headers=h)
    resolved = client.get(f"{R}/{alert['id']}", headers=h).get_json()["alert"]
    assert resolved["status"] == "RESOLVED" and resolved["resolution"] == "AUTO"
    assert client.get(f"{R}?active=true", headers=h).get_json()["total"] == 0

    set_balance(client, h, 2000)  # le risque revient : l'alerte est rouverte
    client.post(f"{R}/analyze", headers=h)
    reopened = client.get(f"{R}/{alert['id']}", headers=h).get_json()["alert"]
    assert reopened["status"] == "OPEN" and reopened["reopen_count"] == 1

    manual = client.post(f"{R}/{alert['id']}/resolve", headers=h, json={"note": "Découvert négocié"})
    assert manual.get_json()["alert"]["resolution"] == "MANUAL"
    assert client.post(f"{R}/{alert['id']}/resolve", headers=h).status_code == 409


def test_forecast_deviation_from_a_previous_assessment(client, register, app):
    admin = register()
    h = auth_header(admin["access_token"])
    set_balance(client, h, 5000, as_of=d(-1))
    with app.app_context():
        db.session.add(RiskAssessment(
            company_id=uuid.UUID(admin["company"]["id"]), as_of=TODAY - timedelta(days=8),
            horizon_days=30, level="OK", score=0, risk_count=0, balance_known=True, warnings=[],
            payload={"risks": [], "opening_balance": "20000.000"},
            projections={"7": {"date": d(-1), "balance": "20000.000"}},
        ))
        db.session.commit()
    assessment = client.post(f"{R}/analyze", headers=h).get_json()["assessment"]
    risk = next(r for r in assessment["risks"] if r["type"] == "FORECAST_DEVIATION")
    assert risk["severity"] == "HIGH"
    assert risk["metrics"]["actual_balance"] == "5000.000"


# ------------------------------------------------------------------ API : agent
def test_explain_endpoint_runs_the_agent_without_llm(client, register, app):
    _, h = shortage_setup(client, register, app)
    assessment_id = client.post(f"{R}/analyze", headers=h).get_json()["assessment"]["id"]
    resp = client.post(f"{R}/assessments/{assessment_id}/explain", headers=h)
    assert resp.status_code == 202, resp.get_json()
    assessment = resp.get_json()["assessment"]
    assert assessment["explanation_status"] == "DONE"
    assert assessment["explanation"]["llm_used"] is False
    assert assessment["explanation"]["explanations"][0]["source"] == "rules"

    detail = client.get(f"{R}/assessments/{assessment_id}", headers=h).get_json()["assessment"]
    assert detail["explanation"]["summary"]


def test_analyze_with_explain_flag(client, register, app):
    _, h = shortage_setup(client, register, app)
    resp = client.post(f"{R}/analyze", headers=h, json={"explain": True})
    assert resp.get_json()["assessment"]["explanation_status"] == "DONE"
    assert client.post(f"{R}/analyze", headers=h, json={"inconnu": 1}).status_code == 422


# ------------------------------------------------------------------ droits et isolation
def test_permissions_and_isolation(client, register, app):
    a, ha = shortage_setup(client, register, app, email="a@a.tn", company="Entreprise A")
    b = register(email="b@b.tn", company="Entreprise B")
    hb = auth_header(b["access_token"])
    director = auth_header(make_user(client, a["access_token"], "dir@a.tn", "DIRECTOR"))

    assessment_id = client.post(f"{R}/analyze", headers=ha).get_json()["assessment"]["id"]
    alert = client.get(f"{R}?active=true", headers=ha).get_json()["items"][0]

    assert client.get(R, headers=director).status_code == 200
    assert client.get(f"{R}/assessments/latest", headers=director).status_code == 200
    assert client.post(f"{R}/analyze", headers=director).status_code == 403
    assert client.post(f"{R}/{alert['id']}/acknowledge", headers=director).status_code == 403
    assert client.post(f"{R}/assessments/{assessment_id}/explain", headers=director).status_code == 403

    assert client.get(R, headers=hb).get_json()["total"] == 0
    assert client.get(f"{R}/{alert['id']}", headers=hb).status_code == 404
    assert client.post(f"{R}/{alert['id']}/acknowledge", headers=hb).status_code == 404
    assert client.get(f"{R}/assessments/{assessment_id}", headers=hb).status_code == 404
    assert client.post(f"{R}/assessments/{assessment_id}/explain", headers=hb).status_code == 404
    assert client.get(f"{R}/assessments/latest", headers=hb).status_code == 404
    assert client.get(f"{R}/summary", headers=hb).get_json()["level"] is None
    assert client.get(R).status_code == 401
    assert client.get(f"{R}?severity=NIMPORTE", headers=ha).status_code == 422