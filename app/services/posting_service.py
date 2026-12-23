"""Transformation d'un document validé en enregistrements métier (tiers, factures, transactions)."""
from decimal import Decimal

from app.extensions import db
from app.models import Invoice, Party, Transaction
from app.models.document import DocumentType as T
from app.models.finance import InvoiceDirection, PartyKind, TransactionSource
from app.validation.keys import invoice_number_key, party_key, transaction_fingerprint
from app.validation.rules import INVOICES, TABULAR, dec, to_date

CHUNK = 500


def _clean(value, size: int) -> str | None:
    text = str(value).strip() if value not in (None, "") else ""
    return text[:size] or None


def prepare_transactions(company_id, doc_type: str, data: dict) -> list[dict]:
    """Lignes prêtes à insérer (avec empreinte), pour un relevé, un tableur, un reçu ou une dépense."""
    if doc_type in TABULAR:
        source = (TransactionSource.BANK_STATEMENT if doc_type == T.BANK_STATEMENT.value
                  else TransactionSource.EXCEL).value
        raw = [(t.get("date"), t.get("amount"), t.get("description"), t.get("reference"),
                t.get("balance"), t.get("category")) for t in data.get("transactions") or []]
    elif doc_type == T.PAYMENT_RECEIPT.value:
        source = TransactionSource.PAYMENT_RECEIPT.value
        amount = dec(data.get("amount"))
        sign = {"inflow": 1, "outflow": -1}.get(data.get("direction"))
        amount = amount * sign if amount is not None and sign else None
        related = f"(facture {data['related_invoice']})" if data.get("related_invoice") else None
        label = " ".join(p for p in ("Règlement", data.get("counterparty"), related) if p)
        raw = [(data.get("payment_date"), amount, label, data.get("reference"), None, data.get("payment_method"))]
    elif doc_type == T.EXPENSE_RECEIPT.value:
        source = TransactionSource.EXPENSE.value
        amount = dec(data.get("amount"))
        raw = [(data.get("expense_date"), -amount if amount is not None else None,
                data.get("merchant") or "Dépense", data.get("receipt_number"), None, data.get("category"))]
    else:
        return []

    currency = str(data.get("currency") or "TND")[:3].upper()
    rows, seen = [], {}
    for line_no, (tx_date, amount, description, reference, balance, category) in enumerate(raw):
        tx_date, amount = to_date(tx_date), dec(amount)
        if tx_date is None or amount is None or amount == 0:
            continue
        description = str(description or "").strip()[:255]
        reference = _clean(reference, 100)
        base = transaction_fingerprint(company_id, tx_date, amount, description, reference, 0)
        n = seen.get(base, 0)
        seen[base] = n + 1
        fingerprint = base if n == 0 else transaction_fingerprint(
            company_id, tx_date, amount, description, reference, n)
        rows.append({
            "company_id": company_id, "tx_date": tx_date, "description": description, "amount": amount,
            "balance": dec(balance), "currency": currency, "category": _clean(category, 100),
            "reference": reference, "source": source, "fingerprint": fingerprint, "line_no": line_no,
        })
    return rows


def existing_fingerprints(company_id, fingerprints: list[str], exclude_document_id=None) -> set[str]:
    found: set[str] = set()
    for i in range(0, len(fingerprints), CHUNK):
        stmt = db.select(Transaction.fingerprint).where(
            Transaction.company_id == company_id,
            Transaction.fingerprint.in_(fingerprints[i:i + CHUNK]),
        )
        if exclude_document_id:
            stmt = stmt.where(Transaction.document_id != exclude_document_id)
        found.update(db.session.scalars(stmt))
    return found


def get_or_create_party(company_id, kind: str, name: str) -> Party:
    key = party_key(name)
    party = db.session.scalar(
        db.select(Party).where(Party.company_id == company_id, Party.kind == kind, Party.name_key == key)
    )
    if party is None:
        party = Party(company_id=company_id, kind=kind, name=name.strip()[:150], name_key=key)
        db.session.add(party)
        db.session.flush()
    return party


def post_document(doc, data: dict) -> dict:
    """Crée les enregistrements métier. L'appelant gère la transaction (commit / rollback)."""
    doc_type = doc.document_type
    if doc_type in INVOICES:
        supplier = doc_type == T.SUPPLIER_INVOICE.value
        kind = (PartyKind.SUPPLIER if supplier else PartyKind.CUSTOMER).value
        name = data.get("supplier") if supplier else data.get("customer")
        party = get_or_create_party(doc.company_id, kind, str(name))
        invoice_date, due = to_date(data["invoice_date"]), to_date(data.get("due_date"))
        number = str(data["invoice_number"]).strip()
        invoice = Invoice(
            company_id=doc.company_id, document_id=doc.id, party_id=party.id,
            direction=(InvoiceDirection.PAYABLE if supplier else InvoiceDirection.RECEIVABLE).value,
            invoice_number=number, number_key=invoice_number_key(number),
            invoice_date=invoice_date, due_date=due or invoice_date, due_date_assumed=due is None,
            total_ht=dec(data.get("total_ht")), tax_amount=dec(data.get("tax")),
            stamp_duty=dec(data.get("stamp_duty")) or Decimal(0), total_ttc=dec(data["total_ttc"]),
            currency=str(data.get("currency") or "TND")[:3].upper(),
        )
        db.session.add(invoice)
        db.session.flush()
        return {"invoice_id": str(invoice.id), "party_id": str(party.id)}

    rows = prepare_transactions(doc.company_id, doc_type, data)
    existing = existing_fingerprints(doc.company_id, [r["fingerprint"] for r in rows], doc.id)
    new = [r for r in rows if r["fingerprint"] not in existing]
    db.session.add_all(Transaction(document_id=doc.id, **r) for r in new)
    db.session.flush()
    return {"transactions_created": len(new), "transactions_skipped": len(rows) - len(new)}


def remove_derived(document_id) -> None:
    """Supprime ce que la validation avait créé (réouverture d'un document)."""
    db.session.execute(db.delete(Transaction).where(Transaction.document_id == document_id))
    db.session.execute(db.delete(Invoice).where(Invoice.document_id == document_id))