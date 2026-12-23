import enum
import uuid

from app.extensions import db
from app.models.base import TimestampMixin, utcnow


class AlertStatus(str, enum.Enum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"


class ExplanationStatus(str, enum.Enum):
    NONE = "NONE"
    PENDING = "PENDING"
    DONE = "DONE"
    FAILED = "FAILED"


def _iso(value):
    return value.isoformat() if value else None


def _s(value):
    return None if value is None else str(value)


class RiskAssessment(db.Model):
    """Une analyse de risques (photographie à une date) : résultat du moteur + explication de l'agent."""

    __tablename__ = "risk_assessments"
    __table_args__ = (db.Index("ix_risk_assessments_company_asof", "company_id", "as_of"),)

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    as_of = db.Column(db.Date, nullable=False)
    horizon_days = db.Column(db.Integer, nullable=False)
    level = db.Column(db.String(10), nullable=False)       # OK | LOW | MEDIUM | HIGH
    score = db.Column(db.Integer, nullable=False, default=0)
    risk_count = db.Column(db.Integer, nullable=False, default=0)
    balance_known = db.Column(db.Boolean, nullable=False, default=False)
    warnings = db.Column(db.JSON)
    payload = db.Column(db.JSON, nullable=False)           # risques, résumé de prévision, solde...
    projections = db.Column(db.JSON)                       # solde prévu à J+7 / J+30 (contrôle ultérieur)
    explanation = db.Column(db.JSON)
    explanation_status = db.Column(
        db.String(10), nullable=False, default=ExplanationStatus.NONE.value
    )
    explanation_requested_at = db.Column(db.DateTime(timezone=True))
    created_by_id = db.Column(db.Uuid, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    def to_dict(self, detail: bool = True):
        data = {
            "id": str(self.id),
            "as_of": _iso(self.as_of),
            "horizon_days": self.horizon_days,
            "level": self.level,
            "score": self.score,
            "risk_count": self.risk_count,
            "balance_known": self.balance_known,
            "warnings": self.warnings or [],
            "explanation_status": self.explanation_status,
            "created_by_id": _s(self.created_by_id),
            "created_at": _iso(self.created_at),
        }
        if detail:
            payload = self.payload or {}
            data.update({
                "risks": payload.get("risks", []),
                "summary": payload.get("summary"),
                "stress": payload.get("stress"),
                "stress_delay_days": payload.get("stress_delay_days"),
                "balance": payload.get("balance"),
                "explanation": self.explanation,
            })
        return data


class RiskAlert(TimestampMixin, db.Model):
    """Alerte persistante : un même risque (même empreinte) reste suivi d'une analyse à l'autre."""

    __tablename__ = "risk_alerts"
    __table_args__ = (
        db.UniqueConstraint("company_id", "fingerprint", name="uq_risk_alerts_company_fingerprint"),
        db.Index("ix_risk_alerts_company_status", "company_id", "status"),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    fingerprint = db.Column(db.String(200), nullable=False)
    risk_type = db.Column(db.String(40), nullable=False)
    severity = db.Column(db.String(10), nullable=False)
    status = db.Column(db.String(15), nullable=False, default=AlertStatus.OPEN.value)
    title = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    rule = db.Column(db.Text)
    metrics = db.Column(db.JSON)
    evidence = db.Column(db.JSON)
    first_detected_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    last_detected_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    last_assessment_id = db.Column(
        db.Uuid, db.ForeignKey("risk_assessments.id", ondelete="SET NULL")
    )
    reopen_count = db.Column(db.Integer, nullable=False, default=0)
    acknowledged_by_id = db.Column(db.Uuid, db.ForeignKey("users.id", ondelete="SET NULL"))
    acknowledged_at = db.Column(db.DateTime(timezone=True))
    note = db.Column(db.String(500))
    resolved_by_id = db.Column(db.Uuid, db.ForeignKey("users.id", ondelete="SET NULL"))
    resolved_at = db.Column(db.DateTime(timezone=True))
    resolution = db.Column(db.String(10))  # AUTO | MANUAL

    def to_dict(self):
        return {
            "id": str(self.id),
            "fingerprint": self.fingerprint,
            "risk_type": self.risk_type,
            "severity": self.severity,
            "status": self.status,
            "title": self.title,
            "message": self.message,
            "rule": self.rule,
            "metrics": self.metrics,
            "evidence": self.evidence,
            "first_detected_at": _iso(self.first_detected_at),
            "last_detected_at": _iso(self.last_detected_at),
            "last_assessment_id": _s(self.last_assessment_id),
            "reopen_count": self.reopen_count,
            "acknowledged_by_id": _s(self.acknowledged_by_id),
            "acknowledged_at": _iso(self.acknowledged_at),
            "note": self.note,
            "resolved_by_id": _s(self.resolved_by_id),
            "resolved_at": _iso(self.resolved_at),
            "resolution": self.resolution,
        }