import uuid
from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.models import Document
from app.validation.rules import Context, run_checks
from tests.conftest import auth_header
from tests.test_module2 import URL, make_pdf, make_user, upload

TODAY = date.today()


def d(offset):
    return (TODAY + timedelta(days=offset)).isoformat()


def invoice_data(number="F-1", party="ABC Informatique", ht=4000.0, tax=760.0, ttc=4760.0,
                 doc_type="SUPPLIER_INVOICE", **extra):
    key = "supplier" if doc_type == "SUPPLIER_INVOICE" else "customer"
    data = {"document_type": doc_type, "invoice_number": number, key: party,
            "invoice_date": d(-5), "due_date": d(25), "total_ht": ht, "tax": tax,
            "stamp_duty": None, "total_ttc": ttc, "currency": "TND"}
    data.update(extra)
    return data


def tabular(lines, doc_type="BANK_STATEMENT"):
    txs = [{"date": d(off), "description": desc, "amount": amount, "balance": None,
            "category": None, "reference": None, "direction_uncertain": False}
           for desc, amount, off in lines]
    return {"document_type": doc_type, "currency": "TND", "opening_balance": None,
            "closing_balance": None, "transaction_count": len(txs), "transactions": txs}


def make_doc(app, client, token, tag, doc_type, data, warnings=()):
    """Importe un fichier unique puis le place en PENDING_REVIEW avec des données connues."""
    doc_id = upload(client, token, (f"{tag}.pdf", make_pdf(tag))).get_json()["items"][0]["id"]
    with app.app_context():
        doc = db.session.get(Document, uuid.UUID(doc_id))
        doc.status, doc.document_type = "PENDING_REVIEW", doc_type
        doc.extracted_data = {**data, "_meta": {"warnings": list(warnings)}}
        doc.extraction_confidence = Decimal("0.95")
        db.session.commit()
    return doc_id


def codes(client, headers, doc_id):
    report = client.get(f"{URL}/{doc_id}/checks", headers=headers).get_json()["report"]
    return {i["code"] for i in report["issues"]}


# ------------------------------------------------------------------ règles pures
def test_rules_detect_inconsistencies():
    ctx = Context(today=TODAY)
    bad = run_checks("SUPPLIER_INVOICE", invoice_data(ttc=5000.0, due_date=d(-20)), ctx)
    found = {i.code for i in bad.issues}
    assert not bad.can_validate
    assert {"TOTALS_MISMATCH", "DUE_BEFORE_INVOICE"} <= found

    negative = run_checks("SUPPLIER_INVOICE", invoice_data(ht=-4000.0, tax=-760.0, ttc=-4760.0), ctx)
    assert "NEGATIVE_AMOUNT" in {i.code for i in negative.issues}

    clean = run_checks("SUPPLIER_INVOICE", invoice_data(), ctx)
    assert clean.can_validate and not clean.warnings


def test_stamp_duty_is_accepted():
    data = invoice_data(ttc=4761.0, stamp_duty=1.0)
    assert run_checks("SUPPLIER_INVOICE", data, Context(today=TODAY)).can_validate


# ------------------------------------------------------------------ validation d'une facture
def test_validate_invoice_creates_party_and_invoice(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    doc_id = make_doc(app, client, token, "a", "SUPPLIER_INVOICE", invoice_data())

    report = client.get(f"{URL}/{doc_id}/checks", headers=h).get_json()["report"]
    assert report["can_validate"] and not report["requires_confirmation"]

    resp = client.post(f"{URL}/{doc_id}/validate", headers=h)
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["document"]["status"] == "VALIDATED"

    invoices = client.get("/api/v1/invoices", headers=h).get_json()["items"]
    assert len(invoices) == 1
    assert invoices[0]["direction"] == "PAYABLE"
    assert invoices[0]["party"]["name"] == "ABC Informatique"
    assert float(invoices[0]["total_ttc"]) == 4760.0
    assert client.get("/api/v1/parties?kind=SUPPLIER", headers=h).get_json()["total"] == 1


def test_blocking_error_then_manual_correction(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    doc_id = make_doc(app, client, token, "a", "SUPPLIER_INVOICE", invoice_data(ttc=5000.0))

    blocked = client.post(f"{URL}/{doc_id}/validate", headers=h)
    assert blocked.status_code == 422
    error = blocked.get_json()["error"]
    assert error["code"] == "validation_failed"
    assert any(i["code"] == "TOTALS_MISMATCH" for i in error["details"])

    fixed = client.patch(f"{URL}/{doc_id}/extracted-data", headers=h, json={"fields": {"total_ttc": 4760}})
    assert fixed.status_code == 200, fixed.get_json()
    assert fixed.get_json()["report"]["can_validate"]
    assert client.patch(f"{URL}/{doc_id}/extracted-data", headers=h,
                        json={"fields": {"total_ttc": 4760}}).status_code == 422  # aucun changement
    assert client.patch(f"{URL}/{doc_id}/extracted-data", headers=h,
                        json={"fields": {"inconnu": 1}}).status_code == 422       # champ inconnu

    assert client.post(f"{URL}/{doc_id}/validate", headers=h).status_code == 200
    doc = client.get(f"{URL}/{doc_id}", headers=h).get_json()["document"]
    assert doc["extracted_data"]["_meta"]["corrected_fields"] == ["total_ttc"]
    assert doc["extracted_data"]["_meta"]["corrections"][0]["changes"]["total_ttc"]["from"] == 5000.0


def test_warnings_require_explicit_confirmation(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    doc_id = make_doc(app, client, token, "a", "SUPPLIER_INVOICE", invoice_data(due_date=None))

    first = client.post(f"{URL}/{doc_id}/validate", headers=h)
    assert first.status_code == 409
    assert first.get_json()["error"]["code"] == "warnings_require_confirmation"

    ok = client.post(f"{URL}/{doc_id}/validate", headers=h, json={"confirm_warnings": True})
    assert ok.status_code == 200
    invoice = client.get("/api/v1/invoices", headers=h).get_json()["items"][0]
    assert invoice["due_date_assumed"] is True and invoice["due_date"] == d(-5)


def test_direction_uncertain_requires_type_confirmation(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    doc_id = make_doc(app, client, token, "a", "SUPPLIER_INVOICE", invoice_data(),
                      warnings=["Sens de la facture déduit par défaut (à vérifier)."])
    assert "INVOICE_DIRECTION_UNCERTAIN" in codes(client, h, doc_id)

    resp = client.patch(f"{URL}/{doc_id}/extracted-data", headers=h, json={
        "document_type": "CUSTOMER_INVOICE",
        "fields": {"customer": "Societe Zeta", "supplier": None}})
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["document"]["document_type"] == "CUSTOMER_INVOICE"
    assert "INVOICE_DIRECTION_UNCERTAIN" not in codes(client, h, doc_id)


# ------------------------------------------------------------------ doublons et tiers
def test_business_duplicate_invoice(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    first = make_doc(app, client, token, "d1", "SUPPLIER_INVOICE", invoice_data(number="F-2026/015"))
    assert client.post(f"{URL}/{first}/validate", headers=h).status_code == 200

    second = make_doc(app, client, token, "d2", "SUPPLIER_INVOICE", invoice_data(number="f2026015"))
    assert "DUPLICATE_INVOICE" in codes(client, h, second)
    assert client.post(f"{URL}/{second}/validate", headers=h).status_code == 422

    marked = client.post(f"{URL}/{second}/mark-duplicate", headers=h, json={})
    assert marked.status_code == 200, marked.get_json()
    document = marked.get_json()["document"]
    assert document["status"] == "DUPLICATE" and document["duplicate_of_id"] == first
    assert client.get(f"{URL}/{second}/file", headers=h).data == make_pdf("d2")  # fichier propre

    reopened = client.post(f"{URL}/{second}/reopen", headers=h, json={"reason": "Fausse alerte"})
    assert reopened.get_json()["document"]["status"] == "PENDING_REVIEW"


def test_similar_party_needs_confirmation(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    first = make_doc(app, client, token, "a", "SUPPLIER_INVOICE",
                     invoice_data(number="F-1", party="ABC Informatique SARL"))
    client.post(f"{URL}/{first}/validate", headers=h)

    second = make_doc(app, client, token, "b", "SUPPLIER_INVOICE",
                      invoice_data(number="F-2", party="ABC Informatique"))
    assert "SIMILAR_PARTY" in codes(client, h, second)
    assert client.post(f"{URL}/{second}/validate", headers=h).status_code == 409


# ------------------------------------------------------------------ relevés et reçus
def test_statement_overlap_is_deduplicated(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    lines = [("Loyer", -1200.0, -10), ("Client Zeta", 3000.0, -8), ("STEG", -145.3, -6)]
    first = make_doc(app, client, token, "s1", "BANK_STATEMENT", tabular(lines))
    assert client.post(f"{URL}/{first}/validate", headers=h).status_code == 200
    assert client.get("/api/v1/transactions", headers=h).get_json()["total"] == 3

    overlapping = lines[1:] + [("Retrait DAB", -300.0, -4)]
    second = make_doc(app, client, token, "s2", "BANK_STATEMENT", tabular(overlapping))
    assert "PARTIAL_OVERLAP" in codes(client, h, second)
    assert client.post(f"{URL}/{second}/validate", headers=h).status_code == 200
    assert client.get("/api/v1/transactions", headers=h).get_json()["total"] == 4

    third = make_doc(app, client, token, "s3", "BANK_STATEMENT", tabular(lines))
    assert "ALL_ALREADY_IMPORTED" in codes(client, h, third)
    assert client.post(f"{URL}/{third}/validate", headers=h).status_code == 422


def test_identical_lines_in_one_statement_are_kept(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    lines = [("Retrait DAB", -300.0, -3), ("Retrait DAB", -300.0, -3)]
    doc_id = make_doc(app, client, token, "s1", "BANK_STATEMENT", tabular(lines))
    assert client.post(f"{URL}/{doc_id}/validate", headers=h).status_code == 200
    assert client.get("/api/v1/transactions", headers=h).get_json()["total"] == 2


def test_payment_receipt_direction_must_be_set(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    data = {"document_type": "PAYMENT_RECEIPT", "reference": "R-1", "payment_date": d(-2),
            "amount": 10000.0, "currency": "TND", "counterparty": "Societe Zeta",
            "direction": None, "payment_method": "transfer", "related_invoice": "V-2026-088"}
    doc_id = make_doc(app, client, token, "r1", "PAYMENT_RECEIPT", data)

    blocked = client.post(f"{URL}/{doc_id}/validate", headers=h)
    assert blocked.status_code == 422
    assert any(i["code"] == "DIRECTION_MISSING" for i in blocked.get_json()["error"]["details"])

    client.patch(f"{URL}/{doc_id}/extracted-data", headers=h, json={"fields": {"direction": "inflow"}})
    assert client.post(f"{URL}/{doc_id}/validate", headers=h).status_code == 409  # facture liée inconnue
    ok = client.post(f"{URL}/{doc_id}/validate", headers=h, json={"confirm_warnings": True})
    assert ok.status_code == 200

    tx = client.get("/api/v1/transactions", headers=h).get_json()["items"][0]
    assert float(tx["amount"]) == 10000.0 and tx["source"] == "PAYMENT_RECEIPT"


# ------------------------------------------------------------------ droits, réouverture, isolation
def test_reopen_and_permissions(client, register, app):
    token = register()["access_token"]
    h = auth_header(token)
    doc_id = make_doc(app, client, token, "a", "SUPPLIER_INVOICE", invoice_data())
    director = auth_header(make_user(client, token, "dir@abc.tn", "DIRECTOR"))
    manager = auth_header(make_user(client, token, "fin@abc.tn", "FINANCIAL_MANAGER"))

    assert client.post(f"{URL}/{doc_id}/validate", headers=director).status_code == 403
    assert client.get(f"{URL}/{doc_id}/checks", headers=director).status_code == 200
    assert client.post(f"{URL}/{doc_id}/validate", headers=manager).status_code == 200
    assert client.get("/api/v1/invoices", headers=director).status_code == 200

    reason = {"reason": "Erreur de saisie"}
    assert client.post(f"{URL}/{doc_id}/reopen", headers=manager, json=reason).status_code == 403
    reopened = client.post(f"{URL}/{doc_id}/reopen", headers=h, json=reason)
    assert reopened.status_code == 200
    assert reopened.get_json()["document"]["status"] == "PENDING_REVIEW"
    assert client.get("/api/v1/invoices", headers=h).get_json()["total"] == 0
    assert client.post(f"{URL}/{doc_id}/validate", headers=h).status_code == 200  # revalidable


def test_module4_data_isolation(client, register, app):
    a = register(email="a@a.tn", company="Entreprise A")
    b = register(email="b@b.tn", company="Entreprise B")
    ha, hb = auth_header(a["access_token"]), auth_header(b["access_token"])
    doc_id = make_doc(app, client, a["access_token"], "a", "SUPPLIER_INVOICE", invoice_data())
    client.post(f"{URL}/{doc_id}/validate", headers=ha)

    assert client.get(f"{URL}/{doc_id}/checks", headers=hb).status_code == 404
    assert client.patch(f"{URL}/{doc_id}/extracted-data", headers=hb,
                        json={"fields": {"total_ttc": 1}}).status_code == 404
    assert client.post(f"{URL}/{doc_id}/mark-duplicate", headers=hb, json={}).status_code == 404
    assert client.get("/api/v1/invoices", headers=hb).get_json()["total"] == 0
    assert client.get("/api/v1/parties", headers=hb).get_json()["total"] == 0
    assert client.get("/api/v1/invoices", headers=ha).get_json()["total"] == 1