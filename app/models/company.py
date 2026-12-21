import uuid

from app.extensions import db
from app.models.base import TimestampMixin


class Company(TimestampMixin, db.Model):
    __tablename__ = "companies"

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    name = db.Column(db.String(150), nullable=False)
    legal_name = db.Column(db.String(200))
    tax_id = db.Column(db.String(50), unique=True)  # matricule fiscal
    address = db.Column(db.String(255))
    phone = db.Column(db.String(30))
    country = db.Column(db.String(2), nullable=False, default="TN")
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    settings = db.relationship(
        "CompanySettings",
        back_populates="company",
        uselist=False,
        cascade="all, delete-orphan",
    )
    users = db.relationship("User", back_populates="company", cascade="all, delete-orphan")

    def to_dict(self):
        return {
            "id": str(self.id),
            "name": self.name,
            "legal_name": self.legal_name,
            "tax_id": self.tax_id,
            "address": self.address,
            "phone": self.phone,
            "country": self.country,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class CompanySettings(TimestampMixin, db.Model):
    """Paramètres financiers utilisés par les modules de prévision et d'alerte."""

    __tablename__ = "company_settings"

    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True
    )
    currency = db.Column(db.String(3), nullable=False, default="TND")
    # Solde en dessous duquel une alerte de niveau MEDIUM est levée
    low_balance_threshold = db.Column(db.Numeric(15, 3), nullable=False, default=0)
    # Solde en dessous duquel une alerte de niveau HIGH est levée
    critical_balance_threshold = db.Column(db.Numeric(15, 3), nullable=False, default=0)
    forecast_horizon_days = db.Column(db.Integer, nullable=False, default=30)
    overdue_alert_days = db.Column(db.Integer, nullable=False, default=3)

    company = db.relationship("Company", back_populates="settings")

    def to_dict(self):
        return {
            "currency": self.currency,
            "low_balance_threshold": str(self.low_balance_threshold),
            "critical_balance_threshold": str(self.critical_balance_threshold),
            "forecast_horizon_days": self.forecast_horizon_days,
            "overdue_alert_days": self.overdue_alert_days,
        }