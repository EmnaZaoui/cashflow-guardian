import io
import shutil
from datetime import date, datetime
from decimal import Decimal

import cv2
import numpy as np
import pytest
from openpyxl import Workbook

from app.extraction.classifier import classify_text
from app.extraction.content import _fitz, read_image
from app.extraction.errors import OcrUnavailable
from app.extraction.ocr_engines import get_engine
from app.extraction.parsers import parse_amount, parse_date
from app.extraction.pipeline import ExtractionRequest, merge_llm_fields, run_extraction
from app.extraction.preprocessing import _rotate, estimate_skew
from app.extraction.settings import ExtractionSettings
from app.models.document import DocumentType as T
from config import Config
from tests.conftest import auth_header
from tests.test_module2 import URL, make_pdf, upload

INVOICE_LINES = [
    "ABC Informatique SARL",
    "MF : 1234567/A",
    "FACTURE No F-2026-015",
    "Date de facture : 10/12/2026",
    "Date d'echeance : 10/01/2027",
    "Client : Societe Delta",
    "Total HT 4 000,000 DT",
    "TVA 19% 760,000 DT",
    "Total TTC 4 760,000 DT",
]


# ------------------------------------------------------------------ helpers
def pdf_bytes(lines):
    fitz = _fitz()
    doc = fitz.open()
    page = doc.new_page()
    y = 60
    for line in lines:
        page.insert_text((50, y), line, fontsize=11)
        y += 18
    data = doc.tobytes()
    doc.close()
    return data


def csv_bytes():
    return (
        "date;libelle;debit;credit;solde\n"
        "01/12/2026;Loyer;1200,000;;8800,000\n"
        "05/12/2026;Virement client;;3000,000;11800,000\n"
    ).encode()


def xlsx_bytes():
    wb = Workbook()
    ws = wb.active
    ws.append(["Date", "Libellé", "Montant"])
    ws.append([datetime(2026, 12, 1), "Loyer", -1200.0])
    ws.append([datetime(2026, 12, 5), "Client Delta", 3000.0])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture()
def auto(app):
    app.config.update(EXTRACTION_AUTO=True, EXTRACTION_ASYNC=False)
    return app


def first_item(resp):
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["items"][0]


# ------------------------------------------------------------------ parsers
def test_parse_amount_formats():
    assert parse_amount("4 760,000 DT") == Decimal("4760")
    assert parse_amount("4.760,500") == Decimal("4760.5")
    assert parse_amount("4,760.500") == Decimal("4760.5")
    assert parse_amount("1.234.567") == Decimal("1234567")
    assert parse_amount("(500)") == Decimal("-500")
    assert parse_amount("-12,5") == Decimal("-12.5")
    assert parse_amount("abc") is None


def test_parse_dates():
    assert parse_date("10/12/2026") == date(2026, 12, 10)
    assert parse_date("2026-12-10") == date(2026, 12, 10)
    assert parse_date("le 5 janvier 2027") == date(2027, 1, 5)
    assert parse_date("pas de date") is None


def test_classifier():
    assert classify_text(["Releve de compte", "Ancien solde 1 000,000"])[0] == T.BANK_STATEMENT.value
    assert classify_text(["Ticket de caisse", "Merci de votre visite"])[0] == T.EXPENSE_RECEIPT.value
    assert classify_text(["Bonjour tout le monde"])[0] == T.UNKNOWN.value


# ------------------------------------------------------------------ anti-hallucination LLM
def test_llm_values_must_exist_in_document():
    text = "Total TTC 4 760,000 DT\nFacture du 10/12/2026"
    wanted = {"invoice_number": "n", "total_ttc": "t", "invoice_date": "d"}
    fields = {"invoice_number": None, "total_ttc": None, "invoice_date": None}
    llm_out = {"invoice_number": "X-999", "total_ttc": "4760", "invoice_date": "2026-12-10"}
    filled, rejected = merge_llm_fields(fields, llm_out, wanted, text)
    assert sorted(filled) == ["invoice_date", "total_ttc"]
    assert rejected == ["invoice_number"]
    assert fields["invoice_number"] is None


# ------------------------------------------------------------------ OpenCV
def test_deskew_estimation():
    img = np.full((800, 1000), 255, dtype=np.uint8)
    for i in range(12):
        cv2.rectangle(img, (100, 80 + i * 55), (800, 88 + i * 55), 0, -1)
    skewed = _rotate(img, 5.0, 255)
    assert abs(estimate_skew(skewed) + 5.0) <= 1.0


# ------------------------------------------------------------------ pipeline direct
def test_pipeline_supplier_invoice(tmp_path):
    path = tmp_path / "facture.pdf"
    path.write_bytes(pdf_bytes(INVOICE_LINES))
    request = ExtractionRequest(path=path, file_kind="PDF", document_type="UNKNOWN",
                                company_name="Societe Delta")
    result = run_extraction(request, ExtractionSettings())
    data = result.data
    assert result.document_type == T.SUPPLIER_INVOICE.value
    assert data["invoice_number"] == "F-2026-015"
    assert data["supplier"].startswith("ABC Informatique")
    assert data["invoice_date"] == "2026-12-10"
    assert data["due_date"] == "2027-01-10"
    assert data["total_ht"] == 4000.0 and data["tax"] == 760.0 and data["total_ttc"] == 4760.0
    assert data["currency"] == "TND"
    assert result.confidence >= 0.9
    assert result.meta["source"] == "pdf_text"


def test_pipeline_customer_invoice_when_we_are_the_issuer(tmp_path):
    path = tmp_path / "facture.pdf"
    path.write_bytes(pdf_bytes(INVOICE_LINES))
    request = ExtractionRequest(path=path, file_kind="PDF", document_type="UNKNOWN",
                                company_name="ABC Informatique")
    result = run_extraction(request, ExtractionSettings())
    assert result.document_type == T.CUSTOMER_INVOICE.value
    assert result.data["customer"] == "Societe Delta"


# ------------------------------------------------------------------ via l'API
def test_upload_triggers_extraction(client, register, auto):
    admin = register(company="Societe Delta")
    item = first_item(upload(client, admin["access_token"], ("f.pdf", pdf_bytes(INVOICE_LINES))))
    assert item["status"] == "PENDING_REVIEW"
    assert item["document_type"] == "SUPPLIER_INVOICE"
    assert item["extracted_data"]["total_ttc"] == 4760.0
    assert item["extraction_confidence"] >= 0.9
    assert "_meta" in item["extracted_data"]

    history = client.get(f"{URL}/{item['id']}", headers=auth_header(admin["access_token"]))
    statuses = [e["to_status"] for e in history.get_json()["document"]["history"]]
    assert statuses == ["UPLOADED", "PROCESSING", "PENDING_REVIEW"]


def test_extraction_then_validation(client, register, auto):
    admin = register(company="Societe Delta")
    token = admin["access_token"]
    item = first_item(upload(client, token, ("f.pdf", pdf_bytes(INVOICE_LINES))))
    resp = client.post(f"{URL}/{item['id']}/validate", headers=auth_header(token), json={"confirm_warnings": True})
    assert resp.status_code == 200
    assert resp.get_json()["document"]["status"] == "VALIDATED"


def test_csv_and_excel_extraction(client, register, auto):
    admin = register()
    token = admin["access_token"]
    csv_item = first_item(upload(client, token, ("releve.csv", csv_bytes())))
    assert csv_item["status"] == "PENDING_REVIEW"
    assert csv_item["document_type"] == "EXCEL_TRANSACTIONS"
    data = csv_item["extracted_data"]
    assert data["transaction_count"] == 2
    assert data["total_in"] == 3000.0 and data["total_out"] == 1200.0
    assert data["opening_balance"] == 10000.0 and data["closing_balance"] == 11800.0
    assert data["transactions"][0]["amount"] == -1200.0

    xlsx_item = first_item(upload(client, token, ("compta.xlsx", xlsx_bytes())))
    assert xlsx_item["status"] == "PENDING_REVIEW"
    assert xlsx_item["extracted_data"]["transaction_count"] == 2


def test_unknown_document_goes_to_review_with_zero_confidence(client, register, auto):
    admin = register()
    lines = ["Ceci est un document sans aucun rapport avec la finance."]
    item = first_item(upload(client, admin["access_token"], ("note.pdf", pdf_bytes(lines))))
    assert item["status"] == "PENDING_REVIEW"
    assert item["document_type"] == "UNKNOWN"
    assert item["extraction_confidence"] == 0.0
    assert "non reconnu" in item["status_reason"]


def test_unreadable_pdf_fails_cleanly(client, register, auto):
    admin = register()
    item = first_item(upload(client, admin["access_token"], ("casse.pdf", make_pdf())))
    assert item["status"] == "FAILED"
    assert item["status_reason"]


def test_wrong_type_for_spreadsheet_fails_then_can_be_fixed(client, register, auto):
    admin = register()
    h = auth_header(admin["access_token"])
    item = first_item(upload(client, admin["access_token"], ("r.csv", csv_bytes())))
    # on force un type incohérent (facture) sur un CSV : échec explicite
    client.post(f"{URL}/{item['id']}/reject", headers=h, json={"reason": "test"})
    client.patch(f"{URL}/{item['id']}", headers=h, json={"document_type": "SUPPLIER_INVOICE"})
    again = client.post(f"{URL}/{item['id']}/reprocess", headers=h).get_json()["document"]
    assert again["status"] == "FAILED"
    # correction du type puis nouveau traitement
    client.patch(f"{URL}/{item['id']}", headers=h, json={"document_type": "BANK_STATEMENT"})
    fixed = client.post(f"{URL}/{item['id']}/reprocess", headers=h).get_json()["document"]
    assert fixed["status"] == "PENDING_REVIEW"


def test_cli_process_pending(client, register, app):
    admin = register(company="Societe Delta")
    item = first_item(upload(client, admin["access_token"], ("f.pdf", pdf_bytes(INVOICE_LINES))))
    assert item["status"] == "UPLOADED"  # EXTRACTION_AUTO=false en test
    result = app.test_cli_runner().invoke(args=["extraction", "process-pending"])
    assert result.exit_code == 0, result.output
    doc = client.get(f"{URL}/{item['id']}", headers=auth_header(admin["access_token"]))
    assert doc.get_json()["document"]["status"] == "PENDING_REVIEW"


# ------------------------------------------------------------------ OCR réel (ignoré sans Tesseract)
def test_real_ocr_on_image(tmp_path):
    settings = ExtractionSettings(
        ocr_engine="tesseract", tesseract_cmd=Config.TESSERACT_CMD,
        tesseract_lang=Config.TESSERACT_LANG,
    )
    if not Config.TESSERACT_CMD and not shutil.which("tesseract"):
        pytest.skip("Tesseract non installé")
    try:
        get_engine(settings)
    except OcrUnavailable:
        pytest.skip("Tesseract non disponible")

    img = np.full((900, 1400, 3), 255, dtype=np.uint8)
    for i, text in enumerate(["FACTURE No F-2026-015", "Total TTC 4 760,000 DT"]):
        cv2.putText(img, text, (60, 200 + i * 150), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (0, 0, 0), 4)
    path = tmp_path / "scan.png"
    cv2.imwrite(str(path), img)
    try:
        content = read_image(path, settings)
    except OcrUnavailable:
        pytest.skip("Langue Tesseract manquante")
    assert "FACTURE" in content.text.upper()