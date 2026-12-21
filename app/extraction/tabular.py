"""Excel / CSV : détection des colonnes et conversion en transactions."""
import csv
import io
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from app.extraction.errors import ExtractionError
from app.extraction.parsers import ParseOutcome, norm, parse_amount, parse_date, summarize_transactions

MAX_ROWS = 20000

# L'ordre compte : un en-tête est rattaché au premier champ qui lui correspond.
_FIELDS = (
    ("debit", ("debit", "sortie", "decaissement", "retrait", "depense")),
    ("credit", ("credit", "entree", "encaissement", "versement", "recette")),
    ("balance", ("solde", "balance")),
    ("date", ("date", "jour")),
    ("amount", ("montant", "amount", "somme")),
    ("reference", ("reference", "ref", "piece", "numero", "cheque")),
    ("category", ("categorie", "rubrique", "nature", "type")),
    ("description", ("libelle", "description", "designation", "intitule", "detail", "motif",
                     "operation", "tiers", "beneficiaire", "fournisseur", "client")),
)


def read_tabular_rows(path: Path, kind: str) -> list[list]:
    rows = _read_csv(path) if kind == "CSV" else _read_xlsx(path)
    if not rows:
        raise ExtractionError("Le fichier ne contient aucune donnée.")
    return rows


def _read_csv(path: Path) -> list[list]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    delimiter = max(";\t|,", key=first.count)
    if first.count(delimiter) == 0:
        delimiter = ";"
    rows = []
    for row in csv.reader(io.StringIO(text), delimiter=delimiter):
        if any(c.strip() for c in row):
            rows.append(row)
        if len(rows) >= MAX_ROWS:
            break
    return rows


def _read_xlsx(path: Path) -> list[list]:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(str(path), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError("Fichier Excel illisible ou corrompu.") from exc
    try:
        for ws in wb.worksheets:
            rows = [list(r) for r in ws.iter_rows(values_only=True, max_row=MAX_ROWS)]
            rows = [r for r in rows if any(c not in (None, "") for c in r)]
            if rows:
                return rows
    finally:
        wb.close()
    return []


def _map_headers(row) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for index, cell in enumerate(row):
        tokens = norm(str(cell)).split() if cell is not None else []
        if not tokens:
            continue
        for name, synonyms in _FIELDS:
            if name not in mapping and any(t.startswith(s) for t in tokens for s in synonyms):
                mapping[name] = index
                break
    return mapping


def _to_date(cell) -> date | None:
    if isinstance(cell, datetime):
        return cell.date()
    if isinstance(cell, date):
        return cell
    return parse_date(str(cell)) if isinstance(cell, str) else None


def _text(cell) -> str | None:
    if cell is None:
        return None
    if isinstance(cell, float) and cell.is_integer():
        cell = int(cell)
    return str(cell).strip() or None


def parse_transactions(rows: list[list], default_currency: str) -> ParseOutcome:
    header_index, mapping = None, {}
    for i, row in enumerate(rows[:25]):
        candidate = _map_headers(row)
        if "date" in candidate and {"amount", "debit", "credit"} & candidate.keys():
            header_index, mapping = i, candidate
            break
    if header_index is None:
        raise ExtractionError(
            "En-têtes introuvables : colonnes « Date » et « Montant » (ou Débit/Crédit) attendues."
        )

    def get(row, key):
        idx = mapping.get(key)
        return row[idx] if idx is not None and idx < len(row) else None

    txs, skipped = [], 0
    for row in rows[header_index + 1:]:
        tx_date = _to_date(get(row, "date"))
        if "debit" in mapping or "credit" in mapping:
            credit, debit = parse_amount(get(row, "credit")), parse_amount(get(row, "debit"))
            amount = None if credit is None and debit is None else abs(credit or 0) - abs(debit or 0)
        else:
            amount = parse_amount(get(row, "amount"))
        if tx_date is None or amount is None or amount == 0:
            skipped += 1
            continue
        txs.append({
            "date": tx_date,
            "description": (_text(get(row, "description")) or "")[:200],
            "amount": Decimal(amount),
            "balance": parse_amount(get(row, "balance")),
            "category": _text(get(row, "category")),
            "reference": _text(get(row, "reference")),
            "direction_uncertain": False,
        })

    warnings = []
    if not txs:
        raise ExtractionError("Aucune transaction valide trouvée dans le fichier.")
    if skipped:
        warnings.append(f"{skipped} ligne(s) ignorée(s) (date ou montant manquant, totaux, notes...).")
    quality = len(txs) / (len(txs) + skipped)
    return ParseOutcome(summarize_transactions(txs, default_currency), warnings, quality)