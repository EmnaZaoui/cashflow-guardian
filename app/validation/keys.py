"""Clés de rapprochement : numéro de facture, nom de tiers, empreinte de transaction."""
import hashlib
import re
from decimal import Decimal

from app.extraction.parsers import norm


def invoice_number_key(number) -> str:
    """« F-2026/015 » et « f2026015 » donnent la même clé."""
    return re.sub(r"[^A-Z0-9]", "", str(number or "").upper())[:60]


def party_key(name) -> str:
    """Nom sans accents, casse ni ponctuation."""
    return norm(str(name or ""))[:150]


def transaction_fingerprint(company_id, tx_date, amount, description, reference, occurrence: int) -> str:
    """`occurrence` distingue deux lignes identiques d'un même document (2 retraits de 300 le même jour)."""
    raw = "|".join((
        str(company_id), tx_date.isoformat(), f"{Decimal(amount):.3f}",
        norm(description or ""), norm(reference or ""), str(occurrence),
    ))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()