import enum
import uuid
from datetime import date, timedelta

from app.extensions import db
from app.models.base import TimestampMixin, utcnow
from app.treasury.recurrence import occurrences


class FlowDirection(str, enum.Enum):
    INFLOW = "INFLOW"
    OUTFLOW = "OUTFLOW"


class Frequency(str, enum.Enum):
    WEEKLY = "WEEKLY"
    MONTHLY = "MONTHLY"
    QUARTERLY = "QUARTERLY"
    YEARLY = "YEARLY"


class PaymentSource(str, enum.Enum):
    MANUAL = "MANUAL"
    RECONCILIATION = "RECONCILIATION"


def _s(value):
    return None if value is None else str(value)


class BalanceSnapshot(db.Model):
    """Solde de trésorerie saisi par un utilisateur (à la fin de la journée `as_of`)."""

    __tablename__ = "balance_snapshots"
    __table_args__ = (db.Index("ix_balance_snapshots_company_asof", "company_id", "as_of"),)

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    as_of = db.Column(db.Date, nullable=False)
    amount = db.Column(db.Numeric(15, 3), nullable=False)  # peut être négatif (découvert)
    note = db.Column(db.String(255))
    created_by_id = db.Column(db.Uuid, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    def to_dict(self):
        return {
            "id": str(self.id),
            "as_of": self.as_of.isoformat(),
            "amount": _s(self.amount),
            "note": self.note,
            "created_by_id": _s(self.created_by_id),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class RecurringFlow(TimestampMixin, db.Model):
    """Entrée ou sortie récurrente (loyer, salaires, abonnement, encaissement régulier...)."""

    __tablename__ = "recurring_flows"

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label = db.Column(db.String(150), nullable=False)
    direction = db.Column(db.String(10), nullable=False)
    amount = db.Column(db.Numeric(15, 3), nullable=False)  # toujours positif
    frequency = db.Column(db.String(10), nullable=False)
    start_date = db.Column(db.Date, nullable=False)  # première occurrence = ancre du calendrier
    end_date = db.Column(db.Date)
    category = db.Column(db.String(50))
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    def to_dict(self):
        today = date.today()
        upcoming = (
            occurrences(self.frequency, self.start_date, self.end_date, today,
                        today + timedelta(days=400))[:3]
            if self.is_active else []
        )
        return {
            "id": str(self.id),
            "label": self.label,
            "direction": self.direction,
            "amount": _s(self.amount),
            "frequency": self.frequency,
            "start_date": self.start_date.isoformat(),
            "end_date": self.end_date.isoformat() if self.end_date else None,
            "category": self.category,
            "is_active": self.is_active,
            "next_occurrences": [d.isoformat() for d in upcoming],
        }


class InvoicePayment(db.Model):
    """Règlement (total ou partiel) d'une facture, éventuellement lié à une transaction."""

    __tablename__ = "invoice_payments"

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    invoice_id = db.Column(
        db.Uuid, db.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # RESTRICT : une transaction rapprochée ne peut pas disparaître sans annuler le règlement
    transaction_id = db.Column(
        db.Uuid, db.ForeignKey("transactions.id", ondelete="RESTRICT"), index=True
    )
    amount = db.Column(db.Numeric(15, 3), nullable=False)
    paid_on = db.Column(db.Date, nullable=False)
    source = db.Column(db.String(20), nullable=False, default=PaymentSource.MANUAL.value)
    note = db.Column(db.String(255))
    created_by_id = db.Column(db.Uuid, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    invoice = db.relationship(
        "Invoice", backref=db.backref("payments", order_by="InvoicePayment.paid_on")
    )

    def to_dict(self):
        return {
            "id": str(self.id),
            "invoice_id": str(self.invoice_id),
            "transaction_id": _s(self.transaction_id),
            "amount": _s(self.amount),
            "paid_on": self.paid_on.isoformat(),
            "source": self.source,
            "note": self.note,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }