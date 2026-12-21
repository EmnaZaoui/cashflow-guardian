import io
import uuid
import zipfile
from pathlib import Path

from app.extensions import db
from app.models import Document
from tests.conftest import auth_header

from datetime import date

URL = "/api/v1/documents"


# ------------------------------------------------------------------ helpers
def make_pdf(tag="a"):
    return b"%PDF-1.4\n" + f"1 0 obj <</Tag ({tag})>> endobj\n".encode() + b"%%EOF\n"


def make_png(tag="a"):
    return b"\x89PNG\r\n\x1a\n" + f"fake-png-{tag}".encode() * 10


def make_xlsx(tag="a"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/workbook.xml", f"<workbook tag='{tag}'/>")
    return buf.getvalue()


def make_csv():
    return "date;libelle;montant\n2026-12-01;Loyer;-1200\n".encode()


def upload(client, token, *files, **form):
    data = {"files": [(io.BytesIO(content), name) for name, content in files], **form}
    return client.post(URL, data=data, headers=auth_header(token), content_type="multipart/form-data")


def stored_files(app):
    return [p for p in Path(app.config["UPLOAD_FOLDER"]).rglob("*") if p.is_file()]


def set_status(app, doc_id, status, **fields):
    with app.app_context():
        doc = db.session.get(Document, uuid.UUID(doc_id))
        doc.status = status
        for key, value in fields.items():
            setattr(doc, key, value)
        db.session.commit()


def make_user(client, admin_token, email, role):
    client.post(
        "/api/v1/users",
        headers=auth_header(admin_token),
        json={
            "email": email,
            "first_name": "Test",
            "last_name": "User",
            "role": role,
            "password": "Passw0rdOK",
        },
    )
    login = client.post("/api/v1/auth/login", json={"email": email, "password": "Passw0rdOK"})
    return login.get_json()["access_token"]


# ------------------------------------------------------------------ import
def test_upload_pdf_ok(client, register, app):
    admin = register()
    resp = upload(client, admin["access_token"], ("facture.pdf", make_pdf()))
    assert resp.status_code == 201
    item = resp.get_json()["items"][0]
    assert item["status"] == "UPLOADED"
    assert item["file_kind"] == "PDF"
    assert item["document_type"] == "UNKNOWN"
    assert item["original_filename"] == "facture.pdf"
    assert "storage_path" not in item
    assert len(stored_files(app)) == 1


def test_upload_all_supported_formats(client, register, app):
    admin = register()
    resp = upload(
        client,
        admin["access_token"],
        ("a.pdf", make_pdf()),
        ("b.png", make_png()),
        ("c.xlsx", make_xlsx()),
        ("d.csv", make_csv()),
    )
    assert resp.status_code == 201
    kinds = sorted(i["file_kind"] for i in resp.get_json()["items"])
    assert kinds == ["CSV", "EXCEL", "IMAGE", "PDF"]
    assert len(stored_files(app)) == 4


def test_fake_file_rejected(client, register, app):
    admin = register()
    resp = upload(client, admin["access_token"], ("virus.pdf", b"MZ\x90\x00 pas un pdf"))
    assert resp.status_code == 422
    body = resp.get_json()["error"]
    assert body["code"] == "upload_failed"
    assert body["details"][0]["code"] == "unsupported_file_type"
    assert stored_files(app) == []


def test_extension_mismatch_rejected(client, register):
    admin = register()
    resp = upload(client, admin["access_token"], ("photo.pdf", make_png()))
    assert resp.status_code == 422
    assert resp.get_json()["error"]["details"][0]["code"] == "extension_mismatch"


def test_empty_file_and_fake_xlsx_rejected(client, register):
    admin = register()
    token = admin["access_token"]
    empty = upload(client, token, ("vide.pdf", b""))
    assert empty.get_json()["error"]["details"][0]["code"] == "empty_file"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "pas un xlsx")
    fake = upload(client, token, ("faux.xlsx", buf.getvalue()))
    assert fake.get_json()["error"]["details"][0]["code"] == "unsupported_file_type"


def test_file_too_large(client, register, app):
    app.config["MAX_UPLOAD_MB"] = 1
    admin = register()
    big = make_pdf() + b"0" * (1024 * 1024)
    resp = upload(client, admin["access_token"], ("gros.pdf", big))
    assert resp.status_code == 422
    assert resp.get_json()["error"]["details"][0]["code"] == "file_too_large"


def test_mixed_batch_partial_success(client, register):
    admin = register()
    resp = upload(
        client, admin["access_token"], ("ok.pdf", make_pdf()), ("bad.pdf", b"MZ not a pdf")
    )
    assert resp.status_code == 201
    body = resp.get_json()
    assert len(body["items"]) == 1
    assert len(body["errors"]) == 1
    assert body["errors"][0]["filename"] == "bad.pdf"


def test_no_file_and_invalid_type_param(client, register):
    admin = register()
    token = admin["access_token"]
    no_file = client.post(URL, data={}, headers=auth_header(token), content_type="multipart/form-data")
    assert no_file.status_code == 400
    bad_type = upload(client, token, ("a.pdf", make_pdf()), document_type="NIMPORTE")
    assert bad_type.status_code == 422


def test_type_compatibility(client, register):
    admin = register()
    token = admin["access_token"]
    bad = upload(client, token, ("a.pdf", make_pdf()), document_type="EXCEL_TRANSACTIONS")
    assert bad.status_code == 422
    assert bad.get_json()["error"]["details"][0]["code"] == "type_incompatible"
    ok = upload(client, token, ("d.csv", make_csv()), document_type="EXCEL_TRANSACTIONS")
    assert ok.status_code == 201
    assert ok.get_json()["items"][0]["document_type"] == "EXCEL_TRANSACTIONS"


# ------------------------------------------------------------------ doublons
def test_duplicate_detection(client, register, app):
    admin = register()
    token = admin["access_token"]
    first = upload(client, token, ("f1.pdf", make_pdf("x"))).get_json()["items"][0]
    second = upload(client, token, ("copie.pdf", make_pdf("x"))).get_json()["items"][0]

    assert second["status"] == "DUPLICATE"
    assert second["duplicate_of_id"] == first["id"]
    assert len(stored_files(app)) == 1  # le fichier n'est pas stocké deux fois

    # le doublon reste téléchargeable (il sert le fichier de l'original)
    dl = client.get(f"{URL}/{second['id']}/file", headers=auth_header(token))
    assert dl.status_code == 200
    assert dl.data == make_pdf("x")


def test_same_file_in_two_companies_is_not_duplicate(client, register, app):
    a = register(email="a@a.tn", company="Entreprise A")
    b = register(email="b@b.tn", company="Entreprise B")
    ra = upload(client, a["access_token"], ("f.pdf", make_pdf("same")))
    rb = upload(client, b["access_token"], ("f.pdf", make_pdf("same")))
    assert ra.get_json()["items"][0]["status"] == "UPLOADED"
    assert rb.get_json()["items"][0]["status"] == "UPLOADED"
    assert len(stored_files(app)) == 2


# ------------------------------------------------------------------ lecture / droits / isolation
def test_download_returns_original_bytes(client, register):
    admin = register()
    token = admin["access_token"]
    content = make_pdf("dl")
    doc = upload(client, token, ("facture.pdf", content)).get_json()["items"][0]
    resp = client.get(f"{URL}/{doc['id']}/file", headers=auth_header(token))
    assert resp.status_code == 200
    assert resp.data == content
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert "attachment" in resp.headers["Content-Disposition"]

    inline = client.get(f"{URL}/{doc['id']}/file?inline=1", headers=auth_header(token))
    assert "inline" in inline.headers["Content-Disposition"]


def test_director_is_read_only(client, register):
    admin = register()
    admin_token = admin["access_token"]
    doc = upload(client, admin_token, ("f.pdf", make_pdf())).get_json()["items"][0]
    director = make_user(client, admin_token, "dir@abc.tn", "DIRECTOR")

    assert upload(client, director, ("g.pdf", make_pdf("g"))).status_code == 403
    assert client.get(URL, headers=auth_header(director)).status_code == 200
    assert client.get(f"{URL}/{doc['id']}", headers=auth_header(director)).status_code == 200
    assert client.get(f"{URL}/{doc['id']}/file", headers=auth_header(director)).status_code == 200
    assert (
        client.patch(f"{URL}/{doc['id']}", headers=auth_header(director), json={"notes": "x"}).status_code
        == 403
    )
    assert client.delete(f"{URL}/{doc['id']}", headers=auth_header(director)).status_code == 403


def test_document_data_isolation(client, register):
    a = register(email="a@a.tn", company="Entreprise A")
    b = register(email="b@b.tn", company="Entreprise B")
    doc = upload(client, a["access_token"], ("secret.pdf", make_pdf("secret"))).get_json()["items"][0]
    hb = auth_header(b["access_token"])

    assert client.get(URL, headers=hb).get_json()["items"] == []
    assert client.get(f"{URL}/{doc['id']}", headers=hb).status_code == 404
    assert client.get(f"{URL}/{doc['id']}/file", headers=hb).status_code == 404
    assert client.patch(f"{URL}/{doc['id']}", headers=hb, json={"notes": "x"}).status_code == 404
    assert client.post(f"{URL}/{doc['id']}/reject", headers=hb, json={"reason": "abc"}).status_code == 404
    assert client.delete(f"{URL}/{doc['id']}", headers=hb).status_code == 404


def test_requires_authentication(client):
    assert client.get(URL).status_code == 401


def test_list_filters_and_pagination(client, register):
    admin = register()
    token = admin["access_token"]
    upload(
        client,
        token,
        ("facture_abc.pdf", make_pdf("1")),
        ("photo.png", make_png()),
        ("releve.csv", make_csv()),
    )
    h = auth_header(token)

    assert client.get(f"{URL}?file_kind=IMAGE", headers=h).get_json()["total"] == 1
    assert client.get(f"{URL}?search=facture", headers=h).get_json()["total"] == 1
    assert client.get(f"{URL}?status=UPLOADED", headers=h).get_json()["total"] == 3
    assert client.get(f"{URL}?status=VALIDATED", headers=h).get_json()["total"] == 0
    assert client.get(f"{URL}?status=NIMPORTE", headers=h).status_code == 422

    page = client.get(f"{URL}?per_page=2", headers=h).get_json()
    assert len(page["items"]) == 2 and page["pages"] == 2


# ------------------------------------------------------------------ modification
def test_patch_document(client, register):
    admin = register()
    h = auth_header(admin["access_token"])
    doc = upload(client, admin["access_token"], ("f.pdf", make_pdf())).get_json()["items"][0]

    ok = client.patch(
        f"{URL}/{doc['id']}", headers=h, json={"document_type": "SUPPLIER_INVOICE", "notes": " à payer "}
    )
    assert ok.status_code == 200
    assert ok.get_json()["document"]["document_type"] == "SUPPLIER_INVOICE"
    assert ok.get_json()["document"]["notes"] == "à payer"

    assert client.patch(f"{URL}/{doc['id']}", headers=h, json={"document_type": "EXCEL_TRANSACTIONS"}).status_code == 422
    assert client.patch(f"{URL}/{doc['id']}", headers=h, json={}).status_code == 422
    assert client.patch(f"{URL}/{doc['id']}", headers=h, json={"status": "VALIDATED"}).status_code == 422


# ------------------------------------------------------------------ workflow des statuts
def test_status_workflow(client, register, app):
    admin = register()
    h = auth_header(admin["access_token"])
    doc = upload(client, admin["access_token"], ("f.pdf", make_pdf())).get_json()["items"][0]
    url = f"{URL}/{doc['id']}"

    # impossible de valider un document non extrait
    assert client.post(f"{url}/validate", headers=h).status_code == 409

    # rejet : motif obligatoire
    assert client.post(f"{url}/reject", headers=h, json={}).status_code == 422
    rejected = client.post(f"{url}/reject", headers=h, json={"reason": "Document illisible"})
    assert rejected.status_code == 200
    assert rejected.get_json()["document"]["status"] == "REJECTED"
    assert rejected.get_json()["document"]["status_reason"] == "Document illisible"

    # retraitement
    again = client.post(f"{url}/reprocess", headers=h)
    assert again.get_json()["document"]["status"] == "UPLOADED"

    # validation après extraction (statut posé directement, le module 3 le fera plus tard)
    set_status(
        app, doc["id"], "PENDING_REVIEW",
        document_type="EXPENSE_RECEIPT",
        extracted_data={
            "document_type": "EXPENSE_RECEIPT", "merchant": "STEG",
            "expense_date": date.today().isoformat(), "amount": 145.3,
            "currency": "TND", "category": "electricity",
        },
    )
    validated = client.post(f"{url}/validate", headers=h)
    assert validated.status_code == 200
    body = validated.get_json()["document"]
    assert body["status"] == "VALIDATED"
    assert body["reviewed_by_id"] == admin["user"]["id"]

    # un document validé est verrouillé
    assert client.patch(url, headers=h, json={"notes": "x"}).status_code == 409
    assert client.delete(url, headers=h).status_code == 409
    assert client.post(f"{url}/reject", headers=h, json={"reason": "trop tard"}).status_code == 409

    # historique complet
    history = client.get(url, headers=h).get_json()["document"]["history"]
    assert [e["to_status"] for e in history] == [
        "UPLOADED", "REJECTED", "UPLOADED", "VALIDATED"
    ]


# ------------------------------------------------------------------ suppression
def test_delete_removes_file_and_duplicates(client, register, app):
    admin = register()
    h = auth_header(admin["access_token"])
    original = upload(client, admin["access_token"], ("f.pdf", make_pdf("z"))).get_json()["items"][0]
    dup = upload(client, admin["access_token"], ("copie.pdf", make_pdf("z"))).get_json()["items"][0]
    assert dup["status"] == "DUPLICATE"
    assert len(stored_files(app)) == 1

    assert client.delete(f"{URL}/{original['id']}", headers=h).status_code == 204
    assert stored_files(app) == []
    assert client.get(f"{URL}/{original['id']}", headers=h).status_code == 404
    assert client.get(f"{URL}/{dup['id']}", headers=h).status_code == 404


def test_delete_duplicate_keeps_original(client, register, app):
    admin = register()
    h = auth_header(admin["access_token"])
    original = upload(client, admin["access_token"], ("f.pdf", make_pdf("k"))).get_json()["items"][0]
    dup = upload(client, admin["access_token"], ("c.pdf", make_pdf("k"))).get_json()["items"][0]

    assert client.delete(f"{URL}/{dup['id']}", headers=h).status_code == 204
    assert client.get(f"{URL}/{original['id']}", headers=h).status_code == 200
    assert len(stored_files(app)) == 1