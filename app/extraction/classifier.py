"""Classification du type de document (règles) et sens des factures (client / fournisseur)."""
import re

from app.extraction.parsers import _CLIENT_LABEL, _SUPPLIER_LABEL, norm
from app.models.document import DocumentType as T

INVOICE = "INVOICE"  
I = re.IGNORECASE


_RULES = (
    (INVOICE, r"\bfacture\b|\binvoice\b", 3),
    (INVOICE, r"facture\s*n[°º]|n[°º]\s*facture", 2),
    (INVOICE, r"date\s*(?:d['’]\s*)?[ée]ch[ée]ance", 2),
    (INVOICE, r"total\s*t\.?t\.?c|total\s*h\.?t|(?<![a-z])t\.?v\.?a(?![a-z])", 1),
    (T.BANK_STATEMENT.value, r"relev[ée]\s+(?:de\s+compte|bancaire|d['’]op[ée]rations)|extrait\s+de\s+compte", 4),
    (T.BANK_STATEMENT.value, r"(?:ancien|nouveau)\s+solde|solde\s+(?:initial|final|pr[ée]c[ée]dent|de\s+cl[ôo]ture)", 3),
    (T.BANK_STATEMENT.value, r"\biban\b|\brib\b", 1),
    (T.PAYMENT_RECEIPT.value, r"re[çc]u\s+de\s+(?:paiement|r[èe]glement)|quittance|attestation\s+de\s+paiement", 4),
    (T.PAYMENT_RECEIPT.value, r"\bre[çc]u\b", 2),
    (T.PAYMENT_RECEIPT.value, r"bon\s+de\s+paiement|avis\s+de\s+(?:paiement|virement)|re[çc]u\s+la\s+somme", 3),
    (T.EXPENSE_RECEIPT.value, r"ticket\s+de\s+caisse|\bticket\b", 3),
    (T.EXPENSE_RECEIPT.value, r"note\s+de\s+frais|justificatif\s+de\s+d[ée]pense", 4),
    (T.EXPENSE_RECEIPT.value, r"\bcaisse\b|rendu\s+monnaie|merci\s+de\s+votre\s+visite", 2),
)
_COMPILED = tuple((t, re.compile(p, I), w) for t, p, w in _RULES)
MIN_SCORE = 3


def classify_text(lines: list[str]) -> tuple[str, int]:
    text = "\n".join(lines)
    scores: dict[str, int] = {}
    for doc_type, pattern, weight in _COMPILED:
        if pattern.search(text):
            scores[doc_type] = scores.get(doc_type, 0) + weight
    if not scores:
        return T.UNKNOWN.value, 0
    best = max(scores, key=scores.get)
    return (best, scores[best]) if scores[best] >= MIN_SCORE else (T.UNKNOWN.value, scores[best])


def _alnum(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def resolve_invoice_direction(lines: list[str], company_name: str, tax_id: str | None):
    """Facture reçue (FOURNISSEUR) ou émise (CLIENT) ? On cherche NOTRE entreprise dans le document."""
    name_n, tax_n = norm(company_name or ""), _alnum(tax_id or "")
    index = None
    for i, line in enumerate(lines):
        if (len(name_n) >= 3 and name_n in norm(line)) or (len(tax_n) >= 5 and tax_n in _alnum(line)):
            index = i
            break
    if index is None:
        return (T.SUPPLIER_INVOICE.value,
                "Sens de la facture indéterminé (entreprise absente du document) : "
                "considérée comme facture fournisseur.")
    window = lines[max(0, index - 2): index + 1]
    if any(_CLIENT_LABEL.search(line) for line in window):
        return T.SUPPLIER_INVOICE.value, None
    if any(_SUPPLIER_LABEL.search(line) for line in window):
        return T.CUSTOMER_INVOICE.value, None
    
    return (T.CUSTOMER_INVOICE.value, None) if index <= 4 else (
        T.SUPPLIER_INVOICE.value, "Sens de la facture déduit par défaut (à vérifier).")