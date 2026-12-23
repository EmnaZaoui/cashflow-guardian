import enum
import uuid

from app.extensions import db
from app.models.base import TimestampMixin, utcnow


class PartyKind(str, enum.Enum):
    SUPPLIER = "SUPPLIER"
    CUSTOMER = "CUSTOMER"


class InvoiceDirection(str, enum.Enum):
    PAYABLE = "PAYABLE"          # facture fournisseur : on doit payer
    RECEIVABLE = "RECEIVABLE"    # facture client : on doit encaisser


class InvoiceStatus(str, enum.Enum):
    OPEN = "OPEN"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    PAID = "PAID"


class TransactionSource(str, enum.Enum):
    BANK_STATEMENT = "BANK_STATEMENT"
    EXCEL = "EXCEL"
    PAYMENT_RECEIPT = "PAYMENT_RECEIPT"
    EXPENSE = "EXPENSE"


def _s(value):
    return None if value is None else str(value)


class Party(TimestampMixin, db.Model):
    """Fournisseur ou client d'une entreprise."""

    __tablename__ = "parties"
    __table_args__ = (
        db.UniqueConstraint("company_id", "kind", "name_key", name="uq_parties_company_kind_key"),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind = db.Column(db.String(10), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    name_key = db.Column(db.String(150), nullable=False)  # nom normalisé (sans accents/casse)
    tax_id = db.Column(db.String(50))

    def to_dict(self):
        return {
            "id": str(self.id),
            "kind": self.kind,
            "name": self.name,
            "tax_id": self.tax_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Invoice(TimestampMixin, db.Model):
    """Facture validée : créance (RECEIVABLE) ou dette (PAYABLE)."""

    __tablename__ = "invoices"
    __table_args__ = (
        db.UniqueConstraint(
            "company_id", "direction", "party_id", "number_key", name="uq_invoices_business_key"
        ),
        db.Index("ix_invoices_company_status_due", "company_id", "status", "due_date"),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    document_id = db.Column(
        db.Uuid, db.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    party_id = db.Column(
        db.Uuid, db.ForeignKey("parties.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    direction = db.Column(db.String(10), nullable=False)
    invoice_number = db.Column(db.String(60), nullable=False)
    number_key = db.Column(db.String(60), nullable=False)  # numéro normalisé (A-Z0-9)
    invoice_date = db.Column(db.Date, nullable=False)
    due_date = db.Column(db.Date, nullable=False)
    due_date_assumed = db.Column(db.Boolean, nullable=False, default=False)
    total_ht = db.Column(db.Numeric(15, 3))
    tax_amount = db.Column(db.Numeric(15, 3))
    stamp_duty = db.Column(db.Numeric(15, 3), nullable=False, default=0)
    total_ttc = db.Column(db.Numeric(15, 3), nullable=False)
    paid_amount = db.Column(db.Numeric(15, 3), nullable=False, default=0)  # alimenté au module 5
    currency = db.Column(db.String(3), nullable=False, default="TND")
    status = db.Column(db.String(20), nullable=False, default=InvoiceStatus.OPEN.value)

    party = db.relationship("Party", lazy="joined")

    def to_dict(self):
        return {
            "id": str(self.id),
            "document_id": str(self.document_id),
            "direction": self.direction,
            "party": {"id": str(self.party.id), "name": self.party.name},
            "invoice_number": self.invoice_number,
            "invoice_date": self.invoice_date.isoformat(),
            "due_date": self.due_date.isoformat(),
            "due_date_assumed": self.due_date_assumed,
            "total_ht": _s(self.total_ht),
            "tax_amount": _s(self.tax_amount),
            "stamp_duty": _s(self.stamp_duty),
            "total_ttc": _s(self.total_ttc),
            "paid_amount": _s(self.paid_amount),
            "remaining": _s(self.total_ttc - self.paid_amount),
            "currency": self.currency,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Transaction(db.Model):
    """Mouvement d'argent (montant signé : + entrée, - sortie)."""

    __tablename__ = "transactions"
    __table_args__ = (
        db.UniqueConstraint("company_id", "fingerprint", name="uq_transactions_company_fingerprint"),
        db.Index("ix_transactions_company_date", "company_id", "tx_date"),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    document_id = db.Column(
        db.Uuid, db.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tx_date = db.Column(db.Date, nullable=False)
    description = db.Column(db.String(255), nullable=False, default="")
    amount = db.Column(db.Numeric(15, 3), nullable=False)
    balance = db.Column(db.Numeric(15, 3))
    currency = db.Column(db.String(3), nullable=False, default="TND")
    category = db.Column(db.String(100))
    reference = db.Column(db.String(100))
    source = db.Column(db.String(20), nullable=False)
    fingerprint = db.Column(db.String(64), nullable=False)
    line_no = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    def to_dict(self):
        return {
            "id": str(self.id),
            "document_id": str(self.document_id),
            "date": self.tx_date.isoformat(),
            "description": self.description,
            "amount": _s(self.amount),
            "balance": _s(self.balance),
            "currency": self.currency,
            "category": self.category,
            "reference": self.reference,
            "source": self.source,
        }