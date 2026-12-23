from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS
import uuid

import pytest

from app.treasury.engine import FlowEvent, Thresholds, build_timeline, summarize
from app.treasury.matching import TxCandidate, suggest
from app.treasury.recurrence import occurrences
from tests.conftest import auth_header
from tests.test_module2 import URL, make_user
from tests.test_module4 import d, invoice_data, make_doc, tabular

T = "/api/v1/treasury"
FLOWS = "/api/v1/recurring-flows"


# ------------------------------------------------------------------ helpers
def add_invoice(app, client, token, tag, doc_type="SUPPLIER_INVOICE", **kw):
    doc_id = make_doc(app, client, token, tag, doc_type, invoice_data(doc_type=doc_type, **kw))
    resp = client.post(f"{URL}/{doc_id}/validate", headers=auth_header(token),
                       json={"confirm_warnings": True})
    assert resp.status_code == 200, resp.get_json()
    return doc_id


def set_balance(client, h, amount, as_of=None):
    body = {"amount": amount, **({"as_of": as_of} if as_of else {})}
    resp = client.post(f"{T}/balance", headers=h, json=body)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


def get_forecast(client, h, query=""):
    resp = client.get(f"{T}/forecast{query}", headers=h)
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()


def by_date(forecast):
    return {e["date"]: float(e["balance"]) for e in forecast["timeline"]}


def find_invoice(client, h, number):
    items = client.get("/api/v1/invoices", headers=h).get_json()["items"]
    return next(i for i in items if i["invoice_number"] == number)


def scenario(client, register, app):
    """20 000 en caisse ; dette 15 000 à J+5 ; créance 10 000 à J+7 ; salaires 8 000 à J+12."""
    token = register()["access_token"]
    h = auth_header(token)
    set_balance(client, h, 20000)
    add_invoice(app, client, token, "p1", number="F-1", party="ABC Informatique",
                ht=15000.0, tax=0.0, ttc=15000.0, due_date=d(5))
    add_invoice(app, client, token, "r1", doc_type="CUSTOMER_INVOICE", number="V-1", party="Societe Zeta",
                ht=10000.0, tax=0.0, ttc=10000.0, due_date=d(7))
    resp = client.post(FLOWS, headers=h, json={
        "label": "Salaires", "direction": "OUTFLOW", "amount": 8000,
        "frequency": "MONTHLY", "start_date": d(12)})
    assert resp.status_code == 201, resp.get_json()
    return token, h


# ------------------------------------------------------------------ fonctions pures
def test_recurrence_rules():
    assert occurrences("MONTHLY", date(2027, 1, 31), None, date(2027, 1, 1), date(2027, 4, 30)) == [
        date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30)]
    assert occurrences("WEEKLY", date(2026, 12, 1), None, date(2026, 12, 10), date(2026, 12, 31)) == [
        date(2026, 12, 15), date(2026, 12, 22), date(2026, 12, 29)]
    assert occurrences("QUARTERLY", date(2026, 11, 15), None, date(2026, 11, 1), date(2027, 12, 31)) == [
        date(2026, 11, 15), date(2027, 2, 15), date(2027, 5, 15), date(2027, 8, 15), date(2027, 11, 15)]
    assert occurrences("YEARLY", date(2024, 2, 29), None, date(2025, 1, 1), date(2028, 12, 31)) == [
        date(2025, 2, 28), date(2026, 2, 28), date(2027, 2, 28), date(2028, 2, 29)]
    assert occurrences("MONTHLY", date(2026, 12, 25), date(2027, 2, 25),
                       date(2026, 12, 1), date(2027, 12, 31)) == [
        date(2026, 12, 25), date(2027, 1, 25), date(2027, 2, 25)]


def test_engine_matches_the_project_example():
    today = date(2026, 12, 13)
    events = [
        FlowEvent(date(2026, 12, 18), Decimal("-15000"), "PAYABLE", "Fournisseur X"),
        FlowEvent(date(2026, 12, 20), Decimal("10000"), "RECEIVABLE", "Client Y"),
        FlowEvent(date(2026, 12, 25), Decimal("-8000"), "RECURRING_OUT", "Salaires"),
    ]
    timeline = build_timeline(Decimal("20000"), today, 30, events)
    balances = {e.date: e.balance for e in timeline}
    assert balances[date(2026, 12, 18)] == Decimal("5000")
    assert balances[date(2026, 12, 20)] == Decimal("15000")
    assert balances[date(2026, 12, 25)] == Decimal("7000")

    summary = summarize(Decimal("20000"), timeline, today, 30,
                        Thresholds(low=Decimal("6000"), critical=Decimal("1000")))
    assert summary["closing_balance"] == Decimal("7000")
    assert summary["min_balance"] == Decimal("5000") and summary["min_balance_date"] == date(2026, 12, 18)
    assert summary["status"] == "LOW"

    week = summarize(Decimal("20000"), timeline, today, 7, Thresholds())
    assert week["closing_balance"] == Decimal("15000") and week["status"] == "OK"

    short = build_timeline(Decimal("10000"), today, 30, events)
    negative = summarize(Decimal("10000"), short, today, 30, Thresholds())
    assert negative["status"] == "NEGATIVE" and negative["first_negative_date"] == date(2026, 12, 18)


def test_matching_confidence_levels():
    invoice = NS(id=uuid.uuid4(), direction="RECEIVABLE", number="V-2026-088", number_key="V2026088",
                 party_name="Societe Zeta SARL", party_key="societe zeta sarl",
                 remaining=Decimal("2500"), due_date=date(2027, 1, 1))

    def tx(description, related=None, inflow=True, free="2500"):
        return TxCandidate(uuid.uuid4(), date(2026, 12, 20), Decimal(free), inflow, description,
                           related, "BANK_STATEMENT")

    levels = {
        "high": suggest([tx("VIR RECU", related="V2026088")], [invoice]),
        "in_label": suggest([tx("Reglement V-2026-088")], [invoice]),
        "medium": suggest([tx("Virement client Zeta")], [invoice]),
        "low": suggest([tx("Virement")], [invoice]),
    }
    assert levels["high"][0]["confidence"] == "HIGH"
    assert levels["in_label"][0]["confidence"] == "HIGH"
    assert levels["medium"][0]["confidence"] == "MEDIUM"
    assert levels["low"][0]["confidence"] == "LOW"
    assert suggest([tx("Virement client Zeta", inflow=False)], [invoice]) == []  # mauvais sens


# ------------------------------------------------------------------ prévision via l'API
def test_forecast_combines_invoices_and_recurring_flows(client, register, app):
    _, h = scenario(client, register, app)
    forecast = get_forecast(client, h)
    balances = by_date(forecast)
    assert balances[d(5)] == 5000.0
    assert balances[d(7)] == 15000.0
    assert balances[d(12)] == 7000.0

    summary = forecast["summary"]
    assert float(summary["opening_balance"]) == 20000.0
    assert float(summary["closing_balance"]) == 7000.0
    assert float(summary["min_balance"]) == 5000.0 and summary["min_balance_date"] == d(5)
    assert summary["status"] == "OK"
    assert forecast["balance"]["source"] == "MANUAL"

    day5 = next(e for e in forecast["timeline"] if e["date"] == d(5))
    assert day5["events"][0]["kind"] == "PAYABLE" and float(day5["outflow"]) == 15000.0

    no_recurring = get_forecast(client, h, "?include_recurring=false")
    assert float(no_recurring["summary"]["closing_balance"]) == 15000.0


def test_forecast_scenario_parameters_and_horizons(client, register, app):
    _, h = scenario(client, register, app)

    delayed = get_forecast(client, h, "?receivable_delay_days=10")
    assert by_date(delayed)[d(12)] == -3000.0
    assert delayed["summary"]["status"] == "NEGATIVE"
    assert delayed["summary"]["first_negative_date"] == d(12)

    summary = client.get(f"{T}/forecast/summary", headers=h).get_json()
    assert set(summary["horizons"]) == {"7", "30", "60", "90"}
    assert float(summary["horizons"]["7"]["closing_balance"]) == 15000.0
    assert float(summary["horizons"]["30"]["closing_balance"]) == 7000.0

    assert client.get(f"{T}/forecast?horizon=45", headers=h).status_code == 422
    assert client.get(f"{T}/forecast?receivable_delay_days=-1", headers=h).status_code == 422


def test_overdue_receivables_are_excluded_by_default(client, register, app):
    token, h = scenario(client, register, app)
    add_invoice(app, client, token, "r2", doc_type="CUSTOMER_INVOICE", number="V-2", party="Societe Zeta",
                ht=4000.0, tax=0.0, ttc=4000.0, due_date=d(-3))

    default = get_forecast(client, h)
    assert "OVERDUE_RECEIVABLES_EXCLUDED" in {w["code"] for w in default["warnings"]}
    assert default["excluded"]["overdue_receivables"]["count"] == 1

    included = get_forecast(client, h, "?include_overdue_receivables=true")
    assert float(included["summary"]["closing_balance"]) == float(default["summary"]["closing_balance"]) + 4000


def test_position_aging_and_net(client, register, app):
    _, h = scenario(client, register, app)
    position = client.get(f"{T}/position", headers=h).get_json()
    assert float(position["receivables"]["total"]) == 10000.0
    assert float(position["payables"]["total"]) == 15000.0
    assert float(position["receivables"]["buckets"]["0_7"]) == 10000.0
    assert float(position["payables"]["buckets"]["0_7"]) == 15000.0
    assert float(position["net_position"]) == 15000.0  # 20 000 + 10 000 - 15 000


# ------------------------------------------------------------------ solde réel
def test_balance_resolution_rules(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    assert client.get(f"{T}/balance", headers=h).get_json()["balance"]["known"] is False

    data = tabular([("Loyer", -1200.0, -10), ("Virement client Zeta", 3000.0, -8), ("STEG", -145.3, -6)])
    for line, balance in zip(data["transactions"], (8800.0, 11800.0, 11654.7)):
        line["balance"] = balance
    first = make_doc(app, client, token, "s1", "BANK_STATEMENT", data)
    assert client.post(f"{URL}/{first}/validate", headers=h).status_code == 200
    balance = client.get(f"{T}/balance", headers=h).get_json()["balance"]
    assert balance["source"] == "BANK_STATEMENT" and balance["anchor_date"] == d(-6)
    assert float(balance["amount"]) == pytest.approx(11654.7)

    # une ligne plus récente sans solde : le solde est ajusté de son montant
    second = make_doc(app, client, token, "s2", "BANK_STATEMENT", tabular([("Retrait DAB", -300.0, -3)]))
    assert client.post(f"{URL}/{second}/validate", headers=h).status_code == 200
    balance = client.get(f"{T}/balance", headers=h).get_json()["balance"]
    assert float(balance["amount"]) == pytest.approx(11354.7)
    assert float(balance["movements_since_anchor"]) == pytest.approx(-300.0)

    # un solde saisi plus ancien que le relevé ne l'emporte pas, un solde du jour oui
    set_balance(client, h, 99999, as_of=d(-9))
    assert client.get(f"{T}/balance", headers=h).get_json()["balance"]["source"] == "BANK_STATEMENT"
    set_balance(client, h, 20000)
    balance = client.get(f"{T}/balance", headers=h).get_json()["balance"]
    assert balance["source"] == "MANUAL" and float(balance["amount"]) == 20000.0
    assert len(client.get(f"{T}/balance/snapshots", headers=h).get_json()["items"]) == 2


def test_balance_validation_rules(client, register):
    h = auth_header(register()["access_token"])
    assert client.post(f"{T}/balance", headers=h, json={"amount": 100, "as_of": d(3)}).status_code == 422
    assert client.post(f"{T}/balance", headers=h, json={}).status_code == 422
    assert client.post(f"{T}/balance", headers=h, json={"amount": 100, "extra": 1}).status_code == 422
    negative = client.post(f"{T}/balance", headers=h, json={"amount": -2500.5})  # découvert autorisé
    assert negative.status_code == 201


# ------------------------------------------------------------------ règlements
def test_partial_payment_updates_status_and_forecast(client, register, app):
    token, h = scenario(client, register, app)
    invoice = find_invoice(client, h, "F-1")
    url = f"/api/v1/invoices/{invoice['id']}/payments"

    paid = client.post(url, headers=h, json={"amount": 5000})
    assert paid.status_code == 201, paid.get_json()
    body = paid.get_json()["invoice"]
    assert body["status"] == "PARTIALLY_PAID" and float(body["remaining"]) == 10000.0
    assert client.post(url, headers=h, json={"amount": 20000}).status_code == 422
    assert client.post(url, headers=h, json={"amount": 100, "paid_on": d(2)}).status_code == 422

    assert by_date(get_forecast(client, h))[d(5)] == 10000.0  # seul le reste est prévu en sortie

    payment_id = paid.get_json()["payment"]["id"]
    cancelled = client.delete(f"{url}/{payment_id}", headers=h)
    assert cancelled.status_code == 200
    assert cancelled.get_json()["invoice"]["status"] == "OPEN"

    # une facture réglée ne peut plus être rouverte au module 4
    client.post(url, headers=h, json={"amount": 15000})
    detail = client.get(f"/api/v1/invoices/{invoice['id']}", headers=h).get_json()
    assert detail["invoice"]["status"] == "PAID" and len(detail["payments"]) == 1
    reopen = client.post(f"{URL}/{invoice['document_id']}/reopen", headers=h, json={"reason": "test"})
    assert reopen.status_code == 409 and reopen.get_json()["error"]["code"] == "invoice_has_payments"
    assert client.post(url, headers=h, json={"amount": 1}).status_code == 409  # déjà soldée


# ------------------------------------------------------------------ rapprochement
def test_reconciliation_from_payment_receipt(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    add_invoice(app, client, token, "r1", doc_type="CUSTOMER_INVOICE", number="V-1", party="Societe Zeta",
                ht=10000.0, tax=0.0, ttc=10000.0, due_date=d(7))
    receipt = {"document_type": "PAYMENT_RECEIPT", "reference": "R-1", "payment_date": d(-1),
               "amount": 10000.0, "currency": "TND", "counterparty": "Societe Zeta",
               "direction": "inflow", "payment_method": "transfer", "related_invoice": "V-1"}
    receipt_doc = make_doc(app, client, token, "rc1", "PAYMENT_RECEIPT", receipt)
    validated = client.post(f"{URL}/{receipt_doc}/validate", headers=h)
    assert validated.status_code == 200, validated.get_json()

    suggestions = client.get(f"{T}/reconciliation/suggestions", headers=h).get_json()
    assert suggestions["count"] == 1
    item = suggestions["items"][0]
    assert item["confidence"] == "HIGH" and float(item["amount"]) == 10000.0

    match = {"transaction_id": item["transaction"]["id"], "invoice_id": item["invoice"]["id"]}
    applied = client.post(f"{T}/reconciliation/apply", headers=h, json={"matches": [match]})
    assert applied.status_code == 200, applied.get_json()
    assert applied.get_json()["applied"][0]["invoice"]["status"] == "PAID"

    assert client.get(f"{T}/reconciliation/suggestions", headers=h).get_json()["count"] == 0
    again = client.post(f"{T}/reconciliation/apply", headers=h, json={"matches": [match]})
    assert again.status_code == 409
    assert float(get_forecast(client, h)["summary"]["total_inflow"]) == 0.0  # plus de créance ouverte

    reopen = client.post(f"{URL}/{receipt_doc}/reopen", headers=h, json={"reason": "test"})
    assert reopen.status_code == 409 and reopen.get_json()["error"]["code"] == "transactions_reconciled"


def test_reconciliation_rejects_wrong_direction(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    add_invoice(app, client, token, "p1", number="F-1", party="ABC Informatique",
                ht=500.0, tax=0.0, ttc=500.0, due_date=d(10))
    inflow = {"document_type": "PAYMENT_RECEIPT", "reference": "R-9", "payment_date": d(-1),
              "amount": 500.0, "currency": "TND", "counterparty": "Client X", "direction": "inflow",
              "payment_method": "cash", "related_invoice": None}
    doc = make_doc(app, client, token, "rc9", "PAYMENT_RECEIPT", inflow)
    assert client.post(f"{URL}/{doc}/validate", headers=h, json={"confirm_warnings": True}).status_code == 200
    tx = client.get("/api/v1/transactions", headers=h).get_json()["items"][0]
    invoice = find_invoice(client, h, "F-1")
    resp = client.post(f"{T}/reconciliation/apply", headers=h,
                       json={"matches": [{"transaction_id": tx["id"], "invoice_id": invoice["id"]}]})
    assert resp.status_code == 422 and resp.get_json()["error"]["code"] == "direction_mismatch"


# ------------------------------------------------------------------ flux récurrents, droits, isolation
def test_recurring_flow_crud_and_validation(client, register):
    h = auth_header(register()["access_token"])
    body = {"label": "Loyer", "direction": "OUTFLOW", "amount": 1200, "frequency": "MONTHLY",
            "start_date": d(3)}
    flow = client.post(FLOWS, headers=h, json=body).get_json()["flow"]
    assert flow["next_occurrences"][0] == d(3)

    assert client.post(FLOWS, headers=h, json={**body, "amount": -5}).status_code == 422
    assert client.post(FLOWS, headers=h, json={**body, "end_date": d(-3)}).status_code == 422
    assert client.post(FLOWS, headers=h, json={**body, "frequency": "DAILY"}).status_code == 422

    patched = client.patch(f"{FLOWS}/{flow['id']}", headers=h, json={"amount": 1300, "is_active": False})
    assert patched.status_code == 200 and patched.get_json()["flow"]["is_active"] is False
    assert client.patch(f"{FLOWS}/{flow['id']}", headers=h, json={"end_date": d(-30)}).status_code == 422
    assert get_forecast(client, h)["summary"]["total_outflow"] == "0.000"  # flux désactivé
    assert client.delete(f"{FLOWS}/{flow['id']}", headers=h).status_code == 204


def test_permissions_and_isolation(client, register):
    a = register(email="a@a.tn", company="Entreprise A")
    b = register(email="b@b.tn", company="Entreprise B")
    ha, hb = auth_header(a["access_token"]), auth_header(b["access_token"])
    director = auth_header(make_user(client, a["access_token"], "dir@a.tn", "DIRECTOR"))

    assert client.post(f"{T}/balance", headers=director, json={"amount": 100}).status_code == 403
    assert client.get(f"{T}/forecast", headers=director).status_code == 200
    assert client.get(f"{T}/position", headers=director).status_code == 200

    snapshot = set_balance(client, ha, 5000)["snapshot"]
    flow = client.post(FLOWS, headers=ha, json={
        "label": "Loyer", "direction": "OUTFLOW", "amount": 1200, "frequency": "MONTHLY",
        "start_date": d(3)}).get_json()["flow"]

    assert client.get(FLOWS, headers=hb).get_json()["items"] == []
    assert client.delete(f"{T}/balance/snapshots/{snapshot['id']}", headers=hb).status_code == 404
    assert client.patch(f"{FLOWS}/{flow['id']}", headers=hb, json={"label": "Hack"}).status_code == 404
    assert client.delete(f"{FLOWS}/{flow['id']}", headers=hb).status_code == 404

    forecast_b = get_forecast(client, hb)
    assert float(forecast_b["summary"]["opening_balance"]) == 0.0
    assert forecast_b["balance"]["known"] is False
    assert client.get(f"{T}/forecast").status_code == 401