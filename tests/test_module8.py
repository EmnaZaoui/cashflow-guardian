import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extraction.content import _fitz
from app.reporting import series
from app.reporting.pdf import safe
from tests.conftest import auth_header
from tests.test_module2 import URL, make_user
from tests.test_module4 import d, make_doc, tabular
from tests.test_module5 import scenario
from tests.test_module7 import S, deficit_setup, generate

DB = "/api/v1/dashboard"
PDF = "/api/v1/reports/financial.pdf"
TODAY = date.today()


def dash(client, h, query=""):
    resp = client.get(f"{DB}{query}", headers=h)
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()


def statement(app, client, token, tag="s1"):
    """Relevé validé : 3 mouvements dans les 30 derniers jours et 1 mouvement ancien (J-45)."""
    data = tabular([("Loyer", -1200.0, -10), ("Client Zeta", 3000.0, -8),
                    ("STEG", -145.3, -6), ("Achats", -500.0, -45)])
    for line, category in zip(data["transactions"], ("Loyer", "Ventes", "Electricité", "Achats")):
        line["category"] = category
    doc_id = make_doc(app, client, token, tag, "BANK_STATEMENT", data)
    resp = client.post(f"{URL}/{doc_id}/validate", headers=auth_header(token))
    assert resp.status_code == 200, resp.get_json()


def party_ids(client, h):
    items = client.get("/api/v1/parties", headers=h).get_json()["items"]
    return {p["name"]: p["id"] for p in items}


# ------------------------------------------------------------------ fonctions pures
def test_series_helpers():
    assert series.granularity(TODAY - timedelta(days=29), TODAY) == "day"
    assert series.granularity(TODAY - timedelta(days=89), TODAY) == "week"
    assert series.granularity(TODAY - timedelta(days=299), TODAY) == "month"

    rows = [(date(2026, 12, 1), Decimal("100"), "A"), (date(2026, 12, 2), Decimal("-40"), "B"),
            (date(2026, 12, 9), Decimal("-10"), None)]
    weekly = series.flow_series(rows, date(2026, 12, 1), date(2026, 12, 14), "week")
    assert len(weekly) == 3 and weekly[0]["period"] == date(2026, 11, 30)
    assert weekly[0]["inflow"] == 100 and weekly[0]["outflow"] == 40 and weekly[0]["net"] == 60
    assert weekly[1]["outflow"] == 10 and weekly[2]["inflow"] == 0

    monthly = series.flow_series(rows, date(2026, 11, 15), date(2027, 1, 10), "month")
    assert [m["period"] for m in monthly] == [date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)]

    breakdown = series.category_breakdown(rows)
    assert [(c["category"], c["share_pct"]) for c in breakdown] == [
        ("B", Decimal("80.0")), (series.UNCATEGORIZED, Decimal("20.0"))]
    assert series.totals(rows)["count"] == 3
    assert series.change_pct(Decimal(150), Decimal(100)) == Decimal("50.0")
    assert series.change_pct(Decimal(1), Decimal(0)) is None


def test_pdf_text_is_sanitized():
    assert safe("a → b ≥ 3 — ’ é") == "a -> b >= 3 - ' é"


# ------------------------------------------------------------------ dashboard
def test_dashboard_overview(client, register, app):
    _, h = scenario(client, register, app)   # 20 000 en caisse, dette 15 000 à J+5, créance 10 000 à J+7
    data = dash(client, h)

    assert data["currency"] == "TND"
    assert data["cash"]["balance"]["amount"] == "20000.000" and data["cash"]["balance"]["source"] == "MANUAL"
    assert data["cash"]["net_position"] == "15000.000"
    fc = data["forecast"]
    assert fc["horizon_days"] == 30 and float(fc["summary"]["min_balance"]) == 5000.0
    assert set(fc["horizons"]) == {"7", "30", "60", "90"}
    assert fc["upcoming_events"][0]["kind"] == "PAYABLE"
    assert float(data["invoices"]["receivables"]["total"]) == 10000.0
    payables = data["invoices"]["payables"]
    assert payables["pending_count"] == 1 and payables["upcoming"][0]["party"]["name"] == "ABC Informatique"
    assert data["risks"]["level"] is None and data["risks"]["active_alerts"]["total"] == 0
    assert data["simulations"]["total"] == 0 and data["recommendations"]["latest_run"] is None
    assert data["documents"]["counts"] == {"VALIDATED": 2} and data["documents"]["to_review"] == 0
    assert dash(client, h, "?horizon=60")["forecast"]["horizon_days"] == 60


def test_flows_period_and_category_filters(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    statement(app, client, token)

    flows = dash(client, h)["flows"]
    assert flows["granularity"] == "day"
    assert float(flows["totals"]["inflow"]) == 3000.0 and float(flows["totals"]["outflow"]) == pytest.approx(1345.3)
    assert flows["totals"]["count"] == 3
    assert float(flows["previous"]["outflow"]) == 500.0                       # le mouvement de J-45
    assert float(flows["change_pct"]["outflow"]) == pytest.approx(169.1, abs=0.1)
    assert [c["category"] for c in flows["by_category"]] == ["Loyer", "Electricité"]

    rent = dash(client, h, "?category=loyer")["flows"]["totals"]            # insensible à la casse
    assert float(rent["outflow"]) == 1200.0 and float(rent["inflow"]) == 0.0 and rent["count"] == 1
    assert dash(client, h, "?category=Non catégorisé")["flows"]["totals"]["count"] == 0

    old = dash(client, h, f"?date_from={d(-50)}&date_to={d(-40)}")["flows"]["totals"]
    assert float(old["outflow"]) == 500.0 and old["count"] == 1
    wide = dash(client, h, f"?date_from={d(-59)}")["flows"]
    assert wide["granularity"] == "week" and len(wide["series"]) >= 8


def test_supplier_and_customer_filters(client, register, app):
    _, h = deficit_setup(client, register, app)
    ids = party_ids(client, h)

    everything = dash(client, h)["invoices"]
    assert everything["receivables"]["count"] == 2 and everything["receivables"]["overdue_count"] == 1
    assert everything["payables"]["count"] == 1

    supplier = dash(client, h, f"?supplier_id={ids['Fournisseur ABC']}")["invoices"]
    assert supplier["payables"]["count"] == 1 and supplier["receivables"]["count"] == 0

    zeta = dash(client, h, f"?customer_id={ids['Societe Zeta']}")["invoices"]
    assert zeta["receivables"]["count"] == 1 and zeta["receivables"]["total"] == "10000.000"
    assert zeta["payables"]["count"] == 0

    delta = dash(client, h, f"?customer_id={ids['Societe Delta']}")["invoices"]["receivables"]
    assert delta["pending_count"] == 0 and delta["overdue"][0]["days_overdue"] == 3

    both = dash(client, h, f"?supplier_id={ids['Fournisseur ABC']}&customer_id={ids['Societe Zeta']}")["invoices"]
    assert both["payables"]["count"] == 1 and both["receivables"]["count"] == 1

    assert client.get(f"{DB}?supplier_id={ids['Societe Zeta']}", headers=h).status_code == 404   # mauvais type
    assert client.get(f"{DB}?customer_id={uuid.uuid4()}", headers=h).status_code == 404


def test_filter_validation_and_period_clamp(client, register):
    h = auth_header(register()["access_token"])
    for query in (f"?date_from={d(-1)}&date_to={d(-9)}", "?date_from=abc", "?horizon=45",
                  "?supplier_id=pas-un-uuid", "?date_from=2020-01-01"):
        assert client.get(f"{DB}{query}", headers=h).status_code == 422, query
    future = dash(client, h, f"?date_to={d(10)}")
    assert "PERIOD_CLAMPED" in {w["code"] for w in future["warnings"]}
    assert future["filters"]["date_to"] == TODAY.isoformat()


def test_dashboard_includes_risks_simulations_and_recommendations(client, register, app):
    _, h = deficit_setup(client, register, app)
    assert client.post("/api/v1/risks/analyze", headers=h).status_code == 201
    saved = client.post(S, headers=h, json={"actions": [{"type": "CUSTOMER_DELAY", "delay_days": 15}],
                                            "save": True, "name": "Retard client"})
    assert saved.status_code == 201
    run = generate(client, h)

    data = dash(client, h)
    assert data["risks"]["level"] == "HIGH" and data["risks"]["active_alerts"]["HIGH"] >= 1
    assert data["risks"]["top_alerts"][0]["severity"] == "HIGH"
    assert data["simulations"]["total"] == 1 and data["simulations"]["latest"][0]["name"] == "Retard client"
    reco = data["recommendations"]
    assert reco["latest_run"]["id"] == run["id"] and reco["latest_run"]["outcome"] == "RESOLVED"
    assert reco["counts"]["PROPOSED"] == len(run["items"])
    assert reco["top"][0]["in_plan"] is True and len(reco["top"]) <= 5
    assert data["documents"]["counts"]["VALIDATED"] == 3


def test_filter_options(client, register, app):
    admin, h = deficit_setup(client, register, app)
    statement(app, client, admin["access_token"])
    options = client.get(f"{DB}/filters", headers=h).get_json()
    assert [s["name"] for s in options["suppliers"]] == ["Fournisseur ABC"]
    assert [c["name"] for c in options["customers"]] == ["Societe Delta", "Societe Zeta"]
    assert set(options["categories"]) == {"Achats", "Electricité", "Loyer", "Ventes"}
    assert options["horizons"] == [7, 30, 60, 90]


# ------------------------------------------------------------------ rapport PDF
def test_financial_pdf(client, register, app):
    _, h = deficit_setup(client, register, app)
    client.post("/api/v1/risks/analyze", headers=h)
    generate(client, h)

    resp = client.get(PDF, headers=h)
    assert resp.status_code == 200 and resp.mimetype == "application/pdf"
    assert resp.data.startswith(b"%PDF") and resp.headers["X-Content-Type-Options"] == "nosniff"
    assert "attachment" in resp.headers["Content-Disposition"] and ".pdf" in resp.headers["Content-Disposition"]
    doc = _fitz().open(stream=resp.data, filetype="pdf")
    text = "".join(page.get_text() for page in doc)
    assert doc.page_count >= 1 and "Rapport financier" in text and "ABC Informatique" in text
    doc.close()

    inline = client.get(f"{PDF}?inline=1&horizon=60", headers=h)
    assert inline.status_code == 200 and "inline" in inline.headers["Content-Disposition"]
    assert client.get(f"{PDF}?supplier_id={uuid.uuid4()}", headers=h).status_code == 404


def test_pdf_with_no_data_still_renders(client, register):
    h = auth_header(register()["access_token"])
    resp = client.get(PDF, headers=h)
    assert resp.status_code == 200 and resp.data.startswith(b"%PDF")


# ------------------------------------------------------------------ droits et isolation
def test_permissions_and_isolation(client, register, app):
    a, ha = deficit_setup(client, register, app, email="a@a.tn", company="Entreprise A")
    b = register(email="b@b.tn", company="Entreprise B")
    hb = auth_header(b["access_token"])
    director = auth_header(make_user(client, a["access_token"], "dir@a.tn", "DIRECTOR"))

    assert client.get(DB, headers=director).status_code == 200
    assert client.get(f"{DB}/filters", headers=director).status_code == 200
    assert client.get(PDF, headers=director).status_code == 200

    supplier_id = party_ids(client, ha)["Fournisseur ABC"]
    assert client.get(f"{DB}?supplier_id={supplier_id}", headers=hb).status_code == 404
    data_b = dash(client, hb)
    assert data_b["invoices"]["payables"]["count"] == 0 and data_b["documents"]["counts"] == {}
    assert data_b["cash"]["balance"]["known"] is False
    assert client.get(f"{DB}/filters", headers=hb).get_json()["suppliers"] == []
    assert client.get(DB).status_code == 401 and client.get(PDF).status_code == 401