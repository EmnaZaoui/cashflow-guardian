"""Schémas de sortie : garantissent la forme du JSON stocké dans documents.extracted_data."""
from datetime import date as _date

from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InvoiceData(_Model):
    document_type: str
    invoice_number: str | None = None
    supplier: str | None = None      # factures fournisseur uniquement
    customer: str | None = None      # factures client uniquement
    invoice_date: _date | None = None
    due_date: _date | None = None
    total_ht: float | None = None
    tax: float | None = None
    stamp_duty: float | None = None  # timbre fiscal tunisien
    total_ttc: float | None = None
    currency: str = "TND"


class PaymentReceiptData(_Model):
    document_type: str
    reference: str | None = None
    payment_date: _date | None = None
    amount: float | None = None
    currency: str = "TND"
    counterparty: str | None = None
    direction: str | None = None         # inflow | outflow | None (à préciser en revue)
    payment_method: str | None = None
    related_invoice: str | None = None


class ExpenseReceiptData(_Model):
    document_type: str
    merchant: str | None = None
    expense_date: _date | None = None
    amount: float | None = None
    currency: str = "TND"
    category: str | None = None
    payment_method: str | None = None
    receipt_number: str | None = None


class Transaction(_Model):
    date: _date
    description: str = ""
    amount: float                    # signé : + entrée, - sortie
    balance: float | None = None
    category: str | None = None
    reference: str | None = None
    direction_uncertain: bool = False


class TransactionsData(_Model):
    document_type: str
    currency: str = "TND"
    opening_balance: float | None = None
    closing_balance: float | None = None
    period_start: _date | None = None
    period_end: _date | None = None
    transaction_count: int = 0
    total_in: float = 0.0
    total_out: float = 0.0
    transactions: list[Transaction] = []