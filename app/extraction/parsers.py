"""Extraction par règles : montants, dates et champs des factures, reçus et relevés."""
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from app.models.document import DocumentType as T

I = re.IGNORECASE
CENTS = Decimal("0.001")  # le dinar tunisien a 3 décimales (millimes)


@dataclass
class ParseOutcome:
    fields: dict
    warnings: list[str] = field(default_factory=list)
    quality: float | None = None  # renseigné pour les relevés/transactions


# --------------------------------------------------------------------------- texte
def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", strip_accents(s).lower()).strip()


# --------------------------------------------------------------------------- montants
_AMOUNT_RE = re.compile(
    r"(?<![\d.,/A-Za-z])(?<![A-Za-z0-9]-)"
    r"(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d{1,3})?"
    r"|\d{1,3}(?:\.\d{3})+(?:,\d{1,3})?"
    r"|\d{1,3}(?:,\d{3})+(?:\.\d{1,3})?"
    r"|\d+(?:[.,]\d{1,3})?)"
    r"(?![\d/])"
)
_PERCENT_RE = re.compile(r"\d+(?:[.,]\d+)?\s*%")
_CURRENCY_WORDS = re.compile(r"\b(?:dt|tnd|dnt|dinars?|eur|usd)\b|[€$]", I)


def parse_amount(raw) -> Decimal | None:
    """Convertit « 4 760,000 DT », « 4.760,500 », « 4,760.500 », « (500) »... en Decimal signé.

    Règle : un séparateur unique est un séparateur décimal (convention tunisienne : 4,760 = 4.760).
    Un séparateur répété (1.234.567) ou les espaces sont des séparateurs de milliers.
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float, Decimal)):
        try:
            return Decimal(str(raw)).quantize(CENTS)
        except InvalidOperation:
            return None
    s = str(raw).strip()
    negative = s.startswith("-") or s.endswith("-") or (s.startswith("(") and s.endswith(")"))
    s = re.sub(r"[^\d.,]", "", s)
    if not re.search(r"\d", s):
        return None
    if "." in s and "," in s:
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        thousands = "," if dec == "." else "."
        s = s.replace(thousands, "").replace(dec, ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        s = s.replace(sep, "") if s.count(sep) > 1 else s.replace(sep, ".")
    try:
        value = Decimal(s).quantize(CENTS)
    except InvalidOperation:
        return None
    return -value if negative else value


# --------------------------------------------------------------------------- dates
_MONTHS = {
    "janvier": 1, "janv": 1, "jan": 1, "fevrier": 2, "fevr": 2, "fev": 2, "mars": 3,
    "avril": 4, "avr": 4, "mai": 5, "juin": 6, "juillet": 7, "juil": 7, "aout": 8,
    "septembre": 9, "sept": 9, "sep": 9, "octobre": 10, "oct": 10, "novembre": 11,
    "nov": 11, "decembre": 12, "dec": 12,
}
_DATE_ISO = re.compile(r"(?<!\d)(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})(?!\d)")
_DATE_NUM = re.compile(r"(?<!\d)(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4}|\d{2})(?!\d)")
_DATE_TXT = re.compile(r"(?<!\d)(\d{1,2})(?:er)?\s+([A-Za-zÀ-ÿ]{3,9})\.?\s+(\d{4})(?!\d)", I)


def _make_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def iter_dates(text: str) -> list[tuple[int, int, date]]:
    """Toutes les dates du texte (jour en premier : convention tunisienne), avec leurs positions."""
    spans = []
    for m in _DATE_ISO.finditer(text):
        y, mo, d = (int(g) for g in m.groups())
        spans.append((m.start(), m.end(), _make_date(y, mo, d)))
    for m in _DATE_NUM.finditer(text):
        d, mo, y = int(m[1]), int(m[2]), int(m[3])
        y += 2000 if y < 100 else 0
        spans.append((m.start(), m.end(), _make_date(y, mo, d) or _make_date(y, d, mo)))
    for m in _DATE_TXT.finditer(text):
        month = _MONTHS.get(strip_accents(m[2]).lower())
        spans.append((m.start(), m.end(), _make_date(int(m[3]), month, int(m[1])) if month else None))

    found, last_end = [], -1
    for start, end, value in sorted(spans, key=lambda s: s[0]):
        if value is None or start < last_end or not 2000 <= value.year <= 2100:
            continue
        found.append((start, end, value))
        last_end = end
    return found


def strip_dates(text: str) -> str:
    for start, end, _ in reversed(iter_dates(text)):
        text = text[:start] + " " * (end - start) + text[end:]
    return text


def parse_date(text: str) -> date | None:
    found = iter_dates(text)
    return found[0][2] if found else None


def amounts_in(text: str) -> list[Decimal]:
    text = strip_dates(_PERCENT_RE.sub(" ", text))
    return [v for m in _AMOUNT_RE.finditer(text) if (v := parse_amount(m.group())) is not None]


def _is_value_only(line: str) -> bool:
    """Ligne ne contenant que des chiffres/devise (ex. « 4 000 DT »), donc la valeur d'une étiquette."""
    rest = _CURRENCY_WORDS.sub(" ", strip_dates(line))
    return not re.search(r"[A-Za-zÀ-ÿ]{2,}", rest)


def collect_amounts(lines: list[str], label_re: re.Pattern, lookahead: int = 2):
    """[(index_ligne, montant)] : montant après l'étiquette, sinon sur la ligne suivante."""
    out = []
    for i, line in enumerate(lines):
        m = label_re.search(line)
        if not m:
            continue
        values = amounts_in(line[m.end():])
        if not values:
            for nxt in lines[i + 1: i + 1 + lookahead]:
                if label_re.search(nxt) or not _is_value_only(nxt):
                    break
                values = amounts_in(nxt)
                if values:
                    break
        if values:
            out.append((i, abs(values[0])))
    return out


def _last(candidates):
    return candidates[-1][1] if candidates else None


def find_date(lines: list[str], label_re: re.Pattern) -> date | None:
    for i, line in enumerate(lines):
        m = label_re.search(line)
        if not m:
            continue
        found = iter_dates(line[m.end():])
        if found:
            return found[0][2]
        if i + 1 < len(lines):
            nxt = iter_dates(lines[i + 1])
            if nxt and len(strip_dates(lines[i + 1]).strip()) <= 20:
                return nxt[0][2]
    return None


def detect_currency(text: str, default: str) -> str:
    if re.search(r"\b(?:tnd|dt|dnt|dinars?)\b|د\.ت", text, I):
        return "TND"
    if re.search(r"€|\beur\b", text, I):
        return "EUR"
    if re.search(r"\$|\busd\b", text, I):
        return "USD"
    return default


# --------------------------------------------------------------------------- étiquettes
_ID = r"([A-Z0-9][A-Z0-9\-/_.]{1,30})"
_INVOICE_NO_RES = (
    re.compile(r"(?:facture|invoice)\s*(?:n[°º]|no\b|num[ée]ro|number|#)\.?\s*[:.\-]?\s*" + _ID, I),
    re.compile(r"(?:n[°º]|num[ée]ro|r[ée]f[ée]rence|r[ée]f\.?)\s*(?:de\s*la\s*|de\s*)?facture\s*[:.\-]?\s*" + _ID, I),
    re.compile(r"(?:facture|invoice)\s*[:#]\s*" + _ID, I),
)
_RECEIPT_NO_RES = (
    re.compile(r"(?:re[çc]u(?:\s*de\s*(?:paiement|r[èe]glement))?|quittance|bon)\s*(?:n[°º]|no\b|num[ée]ro)\.?\s*[:.\-]?\s*" + _ID, I),
    re.compile(r"(?:r[ée]f[ée]rence|r[ée]f\.?)\s*[:.\-]\s*" + _ID, I),
)
_RELATED_INVOICE_RE = re.compile(r"facture\s*(?:n[°º]|no\b|num[ée]ro)?\s*[:.\-]?\s*" + _ID, I)

_SUPPLIER_LABEL = re.compile(r"(?:fournisseur|[ée]metteur|vendeur|exp[ée]diteur)\s*[:\-]?", I)
_CLIENT_LABEL = re.compile(r"(?:client|factur[ée]e?\s*[àa]|destinataire|adress[ée]e?\s*[àa]|acheteur)\s*[:\-]?", I)

_INVOICE_DATE_RE = re.compile(
    r"date\s*(?:de\s*|d['’]\s*)?(?:la\s*)?(?:facture|facturation|[ée]mission|[ée]dition)"
    r"|factur[ée]e?\s*le|[ée]mis(?:e)?\s*le|^\s*date\s*[:\-]", I)
_DUE_DATE_RE = re.compile(
    r"date\s*(?:d['’]\s*)?[ée]ch[ée]ance|[ée]ch[ée]ance|date\s*limite(?:\s*de\s*paiement)?"
    r"|payable\s*(?:avant\s*le|le|au)|[àa]\s*payer\s*avant\s*le|date\s*de\s*r[èe]glement", I)
_TERMS_RE = re.compile(r"(?:paiement|r[èe]glement|payable)[^\n]{0,20}?(\d{1,3})\s*jours", I)

_HT_RE = re.compile(
    r"(?:total|montant|sous[\s-]*total|net)\s*(?:g[ée]n[ée]ral\s*)?(?:h\.?\s?t\.?(?![a-z])|hors\s*tax)", I)
_TTC_STRICT_RE = re.compile(
    r"(?:total|montant|net)\s*(?:g[ée]n[ée]ral\s*)?t\.?\s?t\.?\s?c\.?(?![a-z])|total\s*toutes\s*taxes", I)
_TTC_FALLBACK_RE = re.compile(
    r"net\s*[àa]\s*payer|montant\s*[àa]\s*payer|total\s*[àa]\s*payer|total\s*g[ée]n[ée]ral|montant\s*total", I)
_TAX_TOTAL_RE = re.compile(r"(?:total|montant)\s*t\.?\s?v\.?\s?a\.?(?![a-z])", I)
_TAX_RE = re.compile(r"(?<![a-z])t\.?\s?v\.?\s?a\.?(?![a-z])", I)
_TAX_NOISE = re.compile(r"n[°º]|matricule|\bm\.?f\b|identifiant|intracom|code|siret|assujet", I)
_STAMP_RE = re.compile(r"timbre(?:\s*fiscal)?", I)

_NOISE_LINE = re.compile(
    r"facture|invoice|devis|document|bon\s+de|\bdate\b|n[°º]|total|montant|tva|t\.?t\.?c|client|page"
    r"|t[ée]l|fax|e-?mail|@|www|http|ticket|caisse|re[çc]u|quittance|\d{5,}", I)
_LEGAL_FORM = re.compile(
    r"\b(?:sarl|suarl|s\.a\.r\.l|sas|ste|soci[ée]t[ée]|ets|[ée]tablissements?|groupe|cabinet)\b", I)


def find_invoice_number(text: str) -> str | None:
    return _find_id(text, _INVOICE_NO_RES)


def _find_id(text: str, patterns) -> str | None:
    for pattern in patterns:
        for m in pattern.finditer(text):
            value = m.group(1).strip(".-/_")
            if len(value) >= 2 and any(c.isdigit() for c in value) and not iter_dates(value):
                return value
    return None


def _clean_party(value: str) -> str | None:
    value = value.split("  ")[0].strip(" :-|\t")
    if len(re.findall(r"[A-Za-zÀ-ÿ]", value)) < 3 or iter_dates(value):
        return None
    if re.match(r"(?:adresse|t[ée]l|mf\b|matricule|date|n[°º])", value, I):
        return None
    return value[:120]


def find_party(lines: list[str], label_re: re.Pattern) -> str | None:
    for i, line in enumerate(lines):
        m = label_re.search(line)
        if not m:
            continue
        value = _clean_party(line[m.end():])
        if not value and i + 1 < len(lines):
            value = _clean_party(lines[i + 1])
        if value:
            return value
    return None


def guess_issuer(lines: list[str], company_name: str = "") -> str | None:
    """Émetteur probable : première ligne « propre » de l'en-tête (préférence aux formes juridiques)."""
    own = norm(company_name)
    candidates = []
    for line in lines[:10]:
        seg = line.split("  ")[0].strip()
        if len(re.findall(r"[A-Za-zÀ-ÿ]", seg)) < 3 or _NOISE_LINE.search(seg):
            continue
        if own and own in norm(seg):
            continue
        candidates.append(seg)
    for seg in candidates:
        if _LEGAL_FORM.search(seg):
            return seg[:120]
    return candidates[0][:120] if candidates else None


# --------------------------------------------------------------------------- factures
def check_totals(f: dict) -> bool | None:
    """HT + TVA (+ timbre) = TTC ? None si une valeur manque."""
    ht, tax, ttc = f.get("total_ht"), f.get("tax"), f.get("total_ttc")
    if ht is None or tax is None or ttc is None:
        return None
    stamp = f.get("stamp_duty") or Decimal(0)
    tol = Decimal("0.011")
    return abs(ht + tax + stamp - ttc) <= tol or abs(ht + tax - ttc) <= tol


def _tax(lines: list[str]):
    def clean(cands):
        return [(i, v) for i, v in cands if not _TAX_NOISE.search(lines[i])]

    strict = clean(collect_amounts(lines, _TAX_TOTAL_RE))
    if strict:
        return strict[-1][1]
    cands = clean(collect_amounts(lines, _TAX_RE))
    if not cands:
        return None
    if len(cands) > 1 and all(_PERCENT_RE.search(lines[i]) for i, _ in cands):
        return sum(v for _, v in cands)  # plusieurs taux de TVA (7 %, 13 %, 19 %)
    return cands[-1][1]


def parse_invoice(lines: list[str], doc_type: str, default_currency: str, company_name: str = "") -> ParseOutcome:
    text = "\n".join(lines)
    warnings: list[str] = []
    fields: dict = {"invoice_number": find_invoice_number(text)}

    if doc_type == T.SUPPLIER_INVOICE.value:
        party = find_party(lines, _SUPPLIER_LABEL)
        if not party:
            party = guess_issuer(lines, company_name)
            if party:
                warnings.append("Fournisseur déduit de l'en-tête du document (à vérifier).")
        fields["supplier"] = party
    else:
        fields["customer"] = find_party(lines, _CLIENT_LABEL)

    due = find_date(lines, _DUE_DATE_RE)
    invoice_date = find_date(lines, _INVOICE_DATE_RE)
    if invoice_date is None:
        for _, _, d in iter_dates(text):
            if d != due:
                invoice_date = d
                warnings.append("Date de facture non étiquetée : première date du document utilisée.")
                break
    if due is None and invoice_date is not None:
        m = _TERMS_RE.search(text)
        if m:
            due = invoice_date + timedelta(days=int(m.group(1)))
            warnings.append(f"Échéance calculée à partir de « paiement à {m.group(1)} jours ».")
    fields["invoice_date"], fields["due_date"] = invoice_date, due

    fields["total_ht"] = _last(collect_amounts(lines, _HT_RE))
    fields["tax"] = _tax(lines)
    fields["stamp_duty"] = _last(collect_amounts(lines, _STAMP_RE))
    fields["total_ttc"] = _last(collect_amounts(lines, _TTC_STRICT_RE)) or _last(
        collect_amounts(lines, _TTC_FALLBACK_RE))
    fields["currency"] = detect_currency(text, default_currency)
    return ParseOutcome(fields, warnings)


# --------------------------------------------------------------------------- reçus
_PAY_DATE_RE = re.compile(
    r"date\s*(?:de\s*)?(?:paiement|r[èe]glement|virement|versement|op[ée]ration|encaissement)"
    r"|pay[ée]e?\s*le|r[ée]gl[ée]e?\s*le|^\s*date\s*[:\-]", I)
_PAYER_RE = re.compile(r"(?:re[çc]u\s*de(?!\s*(?:paiement|r[èe]glement))|payeur|vers[ée]\s*par|de\s*la\s*part\s*de)\s*[:\-]?", I)
_PAYEE_RE = re.compile(r"(?:pay[ée]\s*[àa]|b[ée]n[ée]ficiaire|[àa]\s*l['’]ordre\s*de)\s*[:\-]?", I)
_REC_AMOUNT_RE = re.compile(
    r"montant(?:\s*pay[ée])?|net\s*[àa]\s*payer|total(?:\s*t\.?t\.?c\.?)?|somme(?:\s*de)?|r[èe]glement\s*:|vers[ée]\s*:", I)
_EXP_AMOUNT_RE = re.compile(
    r"total(?:\s*(?:t\.?t\.?c\.?|g[ée]n[ée]ral))?|montant|net\s*[àa]\s*payer|[àa]\s*payer|\bttc\b", I)
_METHODS = (
    ("cash", r"esp[èe]ces?"), ("cheque", r"ch[èe]que"), ("transfer", r"virement"),
    ("card", r"carte|\bcb\b|visa|mastercard"), ("draft", r"traite|effet"),
)
_CATEGORIES = (
    ("rent", r"loyer|location\s+bureau"),
    ("electricity", r"\bsteg\b|[ée]lectricit[ée]|\bgaz\b"),
    ("water", r"sonede|\beau\b"),
    ("telecom", r"ooredoo|orange|tunisie\s*telecom|internet|t[ée]l[ée]phone|\bgsm\b"),
    ("fuel", r"carburant|essence|gasoil|diesel|\bagil\b|\bshell\b|total\s*energies"),
    ("transport", r"transport|taxi|p[ée]age|train|louage"),
    ("supplies", r"fourniture|papeterie"),
)


def _method(text: str) -> str | None:
    for name, pattern in _METHODS:
        if re.search(pattern, text, I):
            return name
    return None


def _fallback_amount(text: str) -> Decimal | None:
    values = amounts_in(text)
    return max(values) if values else None


def parse_payment_receipt(lines: list[str], default_currency: str) -> ParseOutcome:
    text = "\n".join(lines)
    warnings: list[str] = []
    payment_date = find_date(lines, _PAY_DATE_RE)
    if payment_date is None:
        found = iter_dates(text)
        payment_date = found[0][2] if found else None

    amount = _last(collect_amounts(lines, _REC_AMOUNT_RE))
    if amount is None:
        amount = _fallback_amount(text)
        if amount is not None:
            warnings.append("Montant déduit (plus grand montant du document).")

    payer, payee = find_party(lines, _PAYER_RE), find_party(lines, _PAYEE_RE)
    direction = "inflow" if payer else "outflow" if payee else None
    related = None
    for m in _RELATED_INVOICE_RE.finditer(text):
        value = m.group(1).strip(".-/_")
        if any(c.isdigit() for c in value) and not iter_dates(value):
            related = value
            break
    return ParseOutcome({
        "reference": _find_id(text, _RECEIPT_NO_RES),
        "payment_date": payment_date,
        "amount": amount,
        "currency": detect_currency(text, default_currency),
        "counterparty": payer or payee,
        "direction": direction,
        "payment_method": _method(text),
        "related_invoice": related,
    }, warnings)


def parse_expense_receipt(lines: list[str], default_currency: str, company_name: str = "") -> ParseOutcome:
    text = "\n".join(lines)
    warnings: list[str] = []
    expense_date = find_date(lines, _PAY_DATE_RE)
    if expense_date is None:
        found = iter_dates(text)
        expense_date = found[0][2] if found else None
    amount = _last(collect_amounts(lines, _EXP_AMOUNT_RE))
    if amount is None:
        amount = _fallback_amount(text)
        if amount is not None:
            warnings.append("Montant déduit (plus grand montant du document).")
    category = "other"
    for name, pattern in _CATEGORIES:
        if re.search(pattern, text, I):
            category = name
            break
    return ParseOutcome({
        "merchant": guess_issuer(lines, company_name),
        "expense_date": expense_date,
        "amount": amount,
        "currency": detect_currency(text, default_currency),
        "category": category,
        "payment_method": _method(text),
        "receipt_number": _find_id(text, _RECEIPT_NO_RES),
    }, warnings)


# --------------------------------------------------------------------------- transactions
def summarize_transactions(txs: list[dict], currency: str, opening=None, closing=None) -> dict:
    txs = sorted(txs, key=lambda t: t["date"])  # tri stable
    if txs and opening is None and txs[0].get("balance") is not None:
        opening = txs[0]["balance"] - txs[0]["amount"]
    if txs and closing is None and txs[-1].get("balance") is not None:
        closing = txs[-1]["balance"]
    return {
        "currency": currency,
        "opening_balance": opening,
        "closing_balance": closing,
        "period_start": txs[0]["date"] if txs else None,
        "period_end": txs[-1]["date"] if txs else None,
        "transaction_count": len(txs),
        "total_in": sum((t["amount"] for t in txs if t["amount"] > 0), Decimal(0)),
        "total_out": sum((-t["amount"] for t in txs if t["amount"] < 0), Decimal(0)),
        "transactions": txs,
    }


_OPEN_BAL_RE = re.compile(r"solde\s*(?:initial|d['’]ouverture|pr[ée]c[ée]dent)|ancien\s*solde", I)
_CLOSE_BAL_RE = re.compile(r"solde\s*(?:final|de\s*cl[ôo]ture)|nouveau\s*solde", I)
_STMT_LINE_RE = re.compile(r"^\s*(\d{1,2}[/\-.]\d{1,2}[/\-.](?:\d{4}|\d{2}))\s+(.*)$")
_CREDIT_WORDS = re.compile(r"vir(?:ement)?\s*(?:re[çc]u|en\s*votre\s*faveur)|versement|remise|encaissement|cr[ée]diteur", I)
_DEBIT_WORDS = re.compile(r"retrait|pr[ée]l[èe]vement|prlv|ch[èe]que|paiement|frais|commission|agios|vir(?:ement)?\s*[ée]mis", I)


def parse_statement_lines(lines: list[str], default_currency: str) -> ParseOutcome:
    """Relevé bancaire PDF/image : lignes « date libellé montant [solde] ».

    Le sens (débit/crédit) est déduit de la variation du solde, sinon du signe « - », sinon de
    mots-clés. Sans indice, on suppose une SORTIE (hypothèse prudente) et on le signale."""
    text = "\n".join(lines)
    opening = _last(collect_amounts(lines, _OPEN_BAL_RE))
    closing = _last(collect_amounts(lines, _CLOSE_BAL_RE))
    txs, uncertain, previous = [], 0, opening

    for line in lines:
        m = _STMT_LINE_RE.match(line)
        if not m:
            continue
        tx_date = parse_date(m.group(1))
        rest = strip_dates(m.group(2))
        matches = list(_AMOUNT_RE.finditer(rest))
        if tx_date is None or not matches:
            continue
        values = [abs(parse_amount(x.group())) for x in matches]
        description = rest[:matches[0].start()].strip(" -")
        amount, balance = (values[-2], values[-1]) if len(values) >= 2 else (values[0], None)

        sign = None
        if balance is not None and previous is not None:
            delta = balance - previous
            if abs(abs(delta) - amount) <= Decimal("0.001"):
                sign = 1 if delta > 0 else -1
        if sign is None and matches[0].start() > 0 and rest[matches[0].start() - 1] == "-":
            sign = -1
        if sign is None:
            sign = 1 if _CREDIT_WORDS.search(description) else -1 if _DEBIT_WORDS.search(description) else None
        unsure = sign is None
        if unsure:
            sign, uncertain = -1, uncertain + 1
        if balance is not None:
            previous = balance
        txs.append({"date": tx_date, "description": description[:200], "amount": sign * amount,
                    "balance": balance, "category": None, "reference": None,
                    "direction_uncertain": unsure})

    warnings = []
    if not txs:
        warnings.append("Aucune transaction détectée (lignes « date libellé montant » attendues).")
    if uncertain:
        warnings.append(f"{uncertain} transaction(s) au sens indéterminé (supposées en sortie) : à vérifier.")
    quality = 0.0 if not txs else 0.5 + 0.5 * (1 - uncertain / len(txs))
    fields = summarize_transactions(txs, detect_currency(text, default_currency), opening, closing)
    return ParseOutcome(fields, warnings, quality)