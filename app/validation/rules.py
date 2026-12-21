"""Contrôles qualité : fonctions pures (aucune dépendance Flask ni base de données).

Le service fournit un `Context` (résultats des requêtes en base) ; ici on ne fait que décider.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from app.models.document import DocumentType as T
from app.validation.issues import Issue, Report
from app.validation.issues import Severity as Sev
from app.validation.keys import party_key

CENT = Decimal("0.001")
MAX_DB_AMOUNT = Decimal("999999999999")
VAT_RATES = (Decimal(0), Decimal(7), Decimal(13), Decimal(19))
INVOICES = {T.SUPPLIER_INVOICE.value, T.CUSTOMER_INVOICE.value}
TABULAR = {T.BANK_STATEMENT.value, T.EXCEL_TRANSACTIONS.value}
SUPPORTED = INVOICES | TABULAR | {T.PAYMENT_RECEIPT.value, T.EXPENSE_RECEIPT.value}
_ORDER = {Sev.ERROR: 0, Sev.WARNING: 1, Sev.INFO: 2}


@dataclass(frozen=True)
class RuleSettings:
    currency: str = "TND"
    max_amount: Decimal = Decimal("1000000")
    anomaly_factor: Decimal = Decimal("5")
    min_confidence: float = 0.6
    max_due_days: int = 365
    max_age_days: int = 730
    future_days: int = 7
    tolerance: Decimal = Decimal("0.011")


@dataclass
class Context:
    today: date
    settings: RuleSettings = field(default_factory=RuleSettings)
    extraction_confidence: float | None = None
    # factures
    party_exists: bool = False
    similar_parties: list = field(default_factory=list)
    duplicate_invoice: dict | None = None
    same_number_other_party: dict | None = None
    similar_invoice: dict | None = None
    party_invoice_count: int = 0
    party_avg_ttc: Decimal | None = None
    # reçus / dépenses / transactions
    related_invoice_found: bool | None = None
    already_imported: int = 0


# --------------------------------------------------------------------------- helpers
def dec(value) -> Decimal | None:
    if value is None or isinstance(value, bool) or str(value).strip() == "":
        return None
    try:
        return Decimal(str(value)).quantize(CENT)
    except (InvalidOperation, ValueError):
        return None


def to_date(value) -> date | None:
    if isinstance(value, date):
        return value
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def money(value: Decimal) -> str:
    return f"{value:,.3f}".replace(",", " ").replace(".", ",")


def _add(out, code, severity, message, field_name=None, meta=None):
    out.append(Issue(code, severity, message, field_name, meta))


def _need(out, value, field_name, label):
    if value is None or value == "":
        _add(out, "MISSING_FIELD", Sev.ERROR, f"{label} manquant.", field_name)


def _amount(out, field_name, label, value, s, allow_zero=False, large=True):
    if value is None:
        return
    if value < 0:
        _add(out, "NEGATIVE_AMOUNT", Sev.ERROR,
             f"{label} négatif ({money(value)}) : les avoirs ne sont pas gérés.", field_name)
    elif value == 0 and not allow_zero:
        _add(out, "ZERO_AMOUNT", Sev.ERROR, f"{label} égal à zéro.", field_name)
    if abs(value) > MAX_DB_AMOUNT:
        _add(out, "AMOUNT_OUT_OF_RANGE", Sev.ERROR, f"{label} hors limites.", field_name)
    elif large and value > s.max_amount:
        _add(out, "AMOUNT_VERY_LARGE", Sev.WARNING,
             f"{label} très élevé ({money(value)}) : vérifie l'extraction.", field_name)


def _date_sanity(out, field_name, label, value, ctx):
    if value is None:
        return
    s = ctx.settings
    if value > ctx.today + timedelta(days=s.future_days):
        _add(out, "DATE_IN_FUTURE", Sev.WARNING, f"{label} dans le futur ({value:%d/%m/%Y}).", field_name)
    elif value < ctx.today - timedelta(days=s.max_age_days):
        _add(out, "DATE_TOO_OLD", Sev.WARNING, f"{label} très ancienne ({value:%d/%m/%Y}).", field_name)


def _currency(out, data, ctx):
    currency = str(data.get("currency") or "").upper()
    if currency and currency != ctx.settings.currency:
        _add(out, "CURRENCY_DIFFERENT", Sev.WARNING,
             f"Devise {currency} différente de la devise de l'entreprise ({ctx.settings.currency}) : "
             "aucune conversion n'est appliquée.", "currency")


# --------------------------------------------------------------------------- qualité d'extraction
def _check_quality(data, ctx, out):
    meta = data.get("_meta") or {}
    s = ctx.settings
    corrected = meta.get("corrected_fields", [])
    if meta.get("manually_corrected"):
        _add(out, "MANUALLY_CORRECTED", Sev.INFO,
             "Champs corrigés manuellement : " + ", ".join(corrected) + ".")
    else:
        conf = ctx.extraction_confidence
        if conf is not None and conf < s.min_confidence:
            _add(out, "LOW_CONFIDENCE", Sev.WARNING,
                 f"Confiance d'extraction faible ({conf:.0%}) : relis le document original.")
        text_conf = meta.get("text_confidence")
        if text_conf is not None and text_conf < 0.5:
            _add(out, "LOW_READABILITY", Sev.WARNING,
                 f"Document peu lisible (qualité OCR {text_conf:.0%}).")
    for note in meta.get("warnings", []):
        if str(note).startswith("Sens de la facture"):
            if not meta.get("document_type_confirmed"):
                _add(out, "INVOICE_DIRECTION_UNCERTAIN", Sev.WARNING,
                     "Le sens de la facture (reçue / émise) est incertain : confirme le type du document.",
                     "document_type")
        elif not meta.get("manually_corrected"):
            _add(out, "EXTRACTION_NOTE", Sev.INFO, str(note))
    llm = [f for f in meta.get("llm_filled_fields", []) if f not in corrected]
    if llm:
        _add(out, "LLM_FILLED_FIELDS", Sev.WARNING,
             "Champs proposés par le LLM local, à vérifier ou corriger : " + ", ".join(llm) + ".")


# --------------------------------------------------------------------------- factures
def _check_invoice(doc_type, d, ctx, out):
    s = ctx.settings
    supplier = doc_type == T.SUPPLIER_INVOICE.value
    party_field, party_label = ("supplier", "Fournisseur") if supplier else ("customer", "Client")
    ht, tax, stamp, ttc = (dec(d.get(k)) for k in ("total_ht", "tax", "stamp_duty", "total_ttc"))
    inv_date, due = to_date(d.get("invoice_date")), to_date(d.get("due_date"))
    party = str(d.get(party_field) or "").strip()
    number = str(d.get("invoice_number") or "").strip()

    _need(out, number, "invoice_number", "Numéro de facture")
    _need(out, party_key(party), party_field, party_label)
    _need(out, inv_date, "invoice_date", "Date de facture")
    _need(out, ttc, "total_ttc", "Total TTC")
    if len(number) > 60:
        _add(out, "FIELD_TOO_LONG", Sev.ERROR, "Numéro de facture trop long (60 caractères max).", "invoice_number")
    if len(party) > 150:
        _add(out, "FIELD_TOO_LONG", Sev.ERROR, f"{party_label} trop long (150 caractères max).", party_field)

    for key, label, value in (("total_ht", "Total HT", ht), ("tax", "TVA", tax), ("stamp_duty", "Timbre fiscal", stamp)):
        _amount(out, key, label, value, s, allow_zero=True, large=False)
    _amount(out, "total_ttc", "Total TTC", ttc, s)

    # HT + TVA (+ timbre fiscal) = TTC
    if None not in (ht, tax, ttc):
        gap_with_stamp = abs(ht + tax + (stamp or Decimal(0)) - ttc)
        gap_without = abs(ht + tax - ttc)
        if min(gap_with_stamp, gap_without) > s.tolerance:
            _add(out, "TOTALS_MISMATCH", Sev.ERROR,
                 f"Incohérence : HT {money(ht)} + TVA {money(tax)}"
                 f"{' + timbre ' + money(stamp) if stamp else ''} ≠ TTC {money(ttc)}.", "total_ttc")
    elif ttc is not None:
        _add(out, "TOTALS_UNVERIFIABLE", Sev.WARNING,
             "HT et/ou TVA absents : la cohérence des totaux n'a pas pu être vérifiée.")
    if ht and tax is not None and ht > 0 and tax >= 0:
        rate = tax / ht * 100
        if min(abs(rate - r) for r in VAT_RATES) > Decimal("0.6"):
            _add(out, "TAX_RATE_UNUSUAL", Sev.WARNING,
                 f"Taux de TVA apparent de {rate:.1f} % (usuels : 0, 7, 13, 19 %). "
                 "Plusieurs taux sur la facture ? Vérifie les montants.", "tax")

    # dates
    if inv_date and due:
        if due < inv_date:
            _add(out, "DUE_BEFORE_INVOICE", Sev.ERROR,
                 "L'échéance est antérieure à la date de facture.", "due_date")
        elif (due - inv_date).days > s.max_due_days:
            _add(out, "DUE_DATE_TOO_FAR", Sev.WARNING,
                 f"Échéance à plus de {s.max_due_days} jours de la facture.", "due_date")
    if due is None:
        _add(out, "DUE_DATE_MISSING", Sev.WARNING,
             "Échéance absente : la facture sera considérée payable à sa date d'émission.", "due_date")
    _date_sanity(out, "invoice_date", "Date de facture", inv_date, ctx)
    if due and due < ctx.today:
        _add(out, "INVOICE_OVERDUE", Sev.INFO, f"Facture déjà échue depuis {(ctx.today - due).days} jour(s).")

    _currency(out, d, ctx)
    if ttc and ctx.party_invoice_count >= 3 and ctx.party_avg_ttc and ttc > ctx.party_avg_ttc * s.anomaly_factor:
        _add(out, "AMOUNT_ANOMALY", Sev.WARNING,
             f"Montant {s.anomaly_factor:.0f}× supérieur à la moyenne des factures de ce tiers "
             f"({money(ctx.party_avg_ttc)}).", "total_ttc")

    # doublons et tiers
    if ctx.duplicate_invoice:
        _add(out, "DUPLICATE_INVOICE", Sev.ERROR,
             f"La facture {ctx.duplicate_invoice['invoice_number']} de ce tiers est déjà enregistrée. "
             "Marque ce document comme doublon.", "invoice_number", ctx.duplicate_invoice)
    if ctx.same_number_other_party:
        _add(out, "SAME_NUMBER_OTHER_PARTY", Sev.WARNING,
             f"Ce numéro existe déjà pour « {ctx.same_number_other_party['party']} » : "
             "doublon avec un nom de tiers mal lu ?", "invoice_number", ctx.same_number_other_party)
    if ctx.similar_invoice:
        _add(out, "POSSIBLE_DUPLICATE", Sev.WARNING,
             "Une facture du même tiers, même date et même montant existe sous un autre numéro "
             f"({ctx.similar_invoice['invoice_number']}).", None, ctx.similar_invoice)
    if party_key(party) and not ctx.party_exists:
        if ctx.similar_parties:
            _add(out, "SIMILAR_PARTY", Sev.WARNING,
                 f"« {party} » ressemble à : {', '.join(ctx.similar_parties)}. Corrige le nom pour "
                 "réutiliser la fiche existante, ou confirme la création d'une nouvelle fiche.", party_field)
        else:
            _add(out, "NEW_PARTY", Sev.INFO, f"Nouveau {party_label.lower()} : « {party} » sera créé.", party_field)


# --------------------------------------------------------------------------- reçus et dépenses
def _check_payment_receipt(d, ctx, out):
    s = ctx.settings
    amount, when = dec(d.get("amount")), to_date(d.get("payment_date"))
    _need(out, amount, "amount", "Montant")
    _need(out, when, "payment_date", "Date de paiement")
    if d.get("direction") not in ("inflow", "outflow"):
        _add(out, "DIRECTION_MISSING", Sev.ERROR,
             "Sens du paiement à préciser (inflow = encaissement, outflow = décaissement).", "direction")
    _amount(out, "amount", "Montant", amount, s)
    _date_sanity(out, "payment_date", "Date de paiement", when, ctx)
    if not str(d.get("counterparty") or "").strip():
        _add(out, "COUNTERPARTY_MISSING", Sev.WARNING, "Payeur / bénéficiaire non identifié.", "counterparty")
    if ctx.related_invoice_found is False:
        _add(out, "RELATED_INVOICE_NOT_FOUND", Sev.WARNING,
             f"La facture {d.get('related_invoice')} n'existe pas encore dans la base.", "related_invoice")
    elif ctx.related_invoice_found:
        _add(out, "RELATED_INVOICE_FOUND", Sev.INFO,
             f"Facture liée {d.get('related_invoice')} trouvée (rapprochement au module 5).")
    _currency(out, d, ctx)
    _duplicate_transaction(out, ctx)


def _check_expense(d, ctx, out):
    s = ctx.settings
    amount, when = dec(d.get("amount")), to_date(d.get("expense_date"))
    _need(out, amount, "amount", "Montant")
    _need(out, when, "expense_date", "Date de la dépense")
    _amount(out, "amount", "Montant", amount, s)
    _date_sanity(out, "expense_date", "Date de la dépense", when, ctx)
    if not str(d.get("merchant") or "").strip():
        _add(out, "MERCHANT_MISSING", Sev.WARNING, "Commerçant non identifié.", "merchant")
    if d.get("category") in (None, "", "other"):
        _add(out, "CATEGORY_UNKNOWN", Sev.INFO, "Catégorie de dépense non reconnue (« other »).", "category")
    _currency(out, d, ctx)
    _duplicate_transaction(out, ctx)


def _duplicate_transaction(out, ctx):
    if ctx.already_imported:
        _add(out, "DUPLICATE_TRANSACTION", Sev.ERROR,
             "Une transaction identique (date, montant, libellé, référence) existe déjà. Si c'est un "
             "paiement distinct, ajoute une référence différente ; sinon marque ce document comme doublon.")


# --------------------------------------------------------------------------- relevés / Excel
def _check_transactions(d, ctx, out):
    s = ctx.settings
    txs = d.get("transactions") or []
    if not txs:
        _add(out, "NO_TRANSACTIONS", Sev.ERROR, "Aucune transaction à enregistrer.")
        return

    amounts = [dec(t.get("amount")) for t in txs]
    dates = [to_date(t.get("date")) for t in txs]
    if any(a is None or a == 0 for a in amounts) or any(x is None for x in dates):
        _add(out, "INVALID_TRANSACTION", Sev.ERROR, "Des lignes ont une date ou un montant invalide ou nul.")
        return
    if any(abs(a) > MAX_DB_AMOUNT for a in amounts):
        _add(out, "AMOUNT_OUT_OF_RANGE", Sev.ERROR, "Un montant dépasse les limites autorisées.")
    elif any(abs(a) > s.max_amount for a in amounts):
        _add(out, "AMOUNT_VERY_LARGE", Sev.WARNING, f"Des montants dépassent {money(s.max_amount)} : vérifie l'extraction.")
    future = [i for i, x in enumerate(dates, 1) if x > ctx.today + timedelta(days=s.future_days)]
    if future:
        _add(out, "DATE_IN_FUTURE", Sev.WARNING, f"{len(future)} ligne(s) datée(s) dans le futur.", None, {"lines": future[:20]})
    uncertain = [i for i, t in enumerate(txs, 1) if t.get("direction_uncertain")]
    if uncertain:
        _add(out, "DIRECTION_UNCERTAIN", Sev.WARNING,
             f"{len(uncertain)} ligne(s) au sens débit/crédit incertain (supposées en sortie) : à corriger.",
             None, {"lines": uncertain[:20]})

    # continuité des soldes : solde précédent + montant = solde de la ligne
    previous, breaks = dec(d.get("opening_balance")), []
    for i, (t, amount) in enumerate(zip(txs, amounts), 1):
        balance = dec(t.get("balance"))
        if balance is not None and previous is not None and abs(previous + amount - balance) > s.tolerance:
            breaks.append(i)
        previous = balance if balance is not None else (previous + amount if previous is not None else None)
    if breaks:
        _add(out, "BALANCE_CONTINUITY", Sev.WARNING,
             f"Les soldes ne s'enchaînent pas sur {len(breaks)} ligne(s) : lignes manquantes ou sens erroné ?",
             None, {"lines": breaks[:20]})
    opening, closing = dec(d.get("opening_balance")), dec(d.get("closing_balance"))
    if opening is not None and closing is not None and abs(opening + sum(amounts) - closing) > s.tolerance:
        _add(out, "CLOSING_BALANCE_MISMATCH", Sev.WARNING,
             f"Solde initial {money(opening)} + mouvements {money(sum(amounts))} ≠ solde final {money(closing)}.")

    if ctx.already_imported >= len(txs):
        _add(out, "ALL_ALREADY_IMPORTED", Sev.ERROR,
             "Toutes les transactions sont déjà enregistrées : ce document est un doublon.")
    elif ctx.already_imported:
        _add(out, "PARTIAL_OVERLAP", Sev.INFO,
             f"{ctx.already_imported} transaction(s) déjà enregistrée(s) seront ignorées "
             f"({len(txs) - ctx.already_imported} nouvelle(s)).")
    _currency(out, d, ctx)


# --------------------------------------------------------------------------- point d'entrée
def run_checks(doc_type: str, data: dict, ctx: Context) -> Report:
    out: list[Issue] = []
    if doc_type not in SUPPORTED:
        _add(out, "DOCUMENT_TYPE_UNKNOWN", Sev.ERROR,
             "Type de document non défini : choisis-le, puis relance l'extraction ou saisis les données.")
        return Report(out)
    if data.get("document_type") != doc_type:
        _add(out, "TYPE_DATA_MISMATCH", Sev.ERROR,
             "Le type du document ne correspond plus aux données extraites : relance l'extraction "
             "ou corrige les données.")
        return Report(out)

    _check_quality(data, ctx, out)
    if doc_type in INVOICES:
        _check_invoice(doc_type, data, ctx, out)
    elif doc_type == T.PAYMENT_RECEIPT.value:
        _check_payment_receipt(data, ctx, out)
    elif doc_type == T.EXPENSE_RECEIPT.value:
        _check_expense(data, ctx, out)
    else:
        _check_transactions(data, ctx, out)
    out.sort(key=lambda issue: _ORDER[issue.severity])  # tri stable : erreurs, avertissements, infos
    return Report(out)