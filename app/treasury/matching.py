"""Suggestions de rapprochement transaction <-> facture (fonctions pures)."""
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.extraction.parsers import norm, strip_accents

_GENERIC = {"societe", "sarl", "suarl", "sas", "ste", "ets", "etablissements", "groupe",
            "cabinet", "services", "service", "company", "tunisie"}
_RANK = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}


@dataclass(frozen=True)
class TxCandidate:
    id: object
    date: date
    free: Decimal          # montant de la transaction pas encore affecté à une facture (positif)
    is_inflow: bool
    description: str
    related_key: str | None  # numéro de facture cité sur un reçu (normalisé)
    source: str


def _alnum(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", strip_accents(text or "").upper())


def _tokens(text: str) -> set[str]:
    return {t for t in norm(text or "").split() if len(t) >= 3 and t not in _GENERIC}


def suggest(txs, invoices, limit: int = 200) -> list[dict]:
    """`invoices` : objets exposant id, direction, number, number_key, party_name, party_key,
    remaining, due_date (cf. forecast_service.OpenInvoice)."""
    out = []
    for tx in txs:
        direction = "RECEIVABLE" if tx.is_inflow else "PAYABLE"
        desc_key, desc_tokens = _alnum(tx.description), _tokens(tx.description)
        for inv in invoices:
            if inv.direction != direction:
                continue
            if tx.related_key and tx.related_key == inv.number_key:
                level, reason = "HIGH", "Numéro de facture cité sur le reçu."
            elif len(inv.number_key) >= 4 and inv.number_key in desc_key:
                level, reason = "HIGH", "Numéro de facture présent dans le libellé."
            elif inv.remaining == tx.free:
                if _tokens(inv.party_key) & desc_tokens:
                    level, reason = "MEDIUM", "Montant identique et tiers cité dans le libellé."
                else:
                    level, reason = "LOW", "Montant identique."
            else:
                continue
            out.append({
                "confidence": level,
                "reason": reason,
                "amount": min(tx.free, inv.remaining),
                "transaction": {"id": tx.id, "date": tx.date, "description": tx.description,
                                "available": tx.free, "source": tx.source},
                "invoice": {"id": inv.id, "number": inv.number, "party": inv.party_name,
                            "remaining": inv.remaining, "due_date": inv.due_date},
            })
    out.sort(key=lambda s: (_RANK[s["confidence"]], -s["transaction"]["date"].toordinal()))
    return out[:limit]