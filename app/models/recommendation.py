import enum
import uuid

from app.extensions import db
from app.models.base import utcnow
from app.models.risk import ExplanationStatus


class RecommendationStatus(str, enum.Enum):
    PROPOSED = "PROPOSED"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"   


def _iso(value):
    return value.isoformat() if value else None


def _s(value):
    return None if value is None else str(value)


class RecommendationRun(db.Model):
    """Une génération de recommandations (photographie à une date)."""

    __tablename__ = "recommendation_runs"
    __table_args__ = (db.Index("ix_reco_runs_company_asof", "company_id", "as_of"),)

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    as_of = db.Column(db.Date, nullable=False)
    horizon_days = db.Column(db.Integer, nullable=False)
    reference = db.Column(db.String(8), nullable=False)    # BASE | STRESS
    outcome = db.Column(db.String(12), nullable=False)     # NO_ACTION | RESOLVED | PARTIAL | NO_SOLUTION | NO_DATA
    summary = db.Column(db.Text, nullable=False)
    situation = db.Column(db.JSON, nullable=False)
    plan = db.Column(db.JSON)
    risks = db.Column(db.JSON)
    warnings = db.Column(db.JSON)
    explanation = db.Column(db.JSON)
    explanation_status = db.Column(
        db.String(10), nullable=False, default=ExplanationStatus.NONE.value
    )
    explanation_requested_at = db.Column(db.DateTime(timezone=True))
    created_by_id = db.Column(db.Uuid, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    items = db.relationship(
        "Recommendation", back_populates="run", cascade="all, delete-orphan",
        order_by="Recommendation.priority",
    )

    def to_dict(self, detail: bool = True):
        data = {
            "id": str(self.id),
            "as_of": _iso(self.as_of),
            "horizon_days": self.horizon_days,
            "reference": self.reference,
            "outcome": self.outcome,
            "summary": self.summary,
            "explanation_status": self.explanation_status,
            "created_by_id": _s(self.created_by_id),
            "created_at": _iso(self.created_at),
        }
        if detail:
            data.update({
                "situation": self.situation,
                "plan": self.plan,
                "risks": self.risks or [],
                "warnings": self.warnings or [],
                "explanation": self.explanation,
                "items": [item.to_dict() for item in self.items],
            })
        return data


class Recommendation(db.Model):
    """Une proposition, testée par le simulateur, à valider par un humain."""

    __tablename__ = "recommendations"
    __table_args__ = (db.Index("ix_recommendations_company_status", "company_id", "status"),)

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    run_id = db.Column(
        db.Uuid, db.ForeignKey("recommendation_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    key = db.Column(db.String(120), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    priority = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(250), nullable=False)
    rationale = db.Column(db.Text, nullable=False)          # justification générée par règles
    llm_text = db.Column(db.Text)                           # justification rédigée par le LLM 
    actions = db.Column(db.JSON)
    facts = db.Column(db.JSON)
    simulation = db.Column(db.JSON)
    simulated = db.Column(db.Boolean, nullable=False, default=False)
    in_plan = db.Column(db.Boolean, nullable=False, default=False)
    status = db.Column(db.String(12), nullable=False, default=RecommendationStatus.PROPOSED.value)
    decided_by_id = db.Column(db.Uuid, db.ForeignKey("users.id", ondelete="SET NULL"))
    decided_at = db.Column(db.DateTime(timezone=True))
    decision_note = db.Column(db.String(500))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    run = db.relationship("RecommendationRun", back_populates="items")

    def to_dict(self):
        return {
            "id": str(self.id),
            "run_id": str(self.run_id),
            "key": self.key,
            "kind": self.kind,
            "priority": self.priority,
            "title": self.title,
            "rationale": self.rationale,
            "llm_explanation": self.llm_text,
            "actions": self.actions or [],
            "facts": self.facts or {},
            "simulated": self.simulated,
            "in_plan": self.in_plan,
            "simulation": self.simulation,
            "status": self.status,
            "decided_by_id": _s(self.decided_by_id),
            "decided_at": _iso(self.decided_at),
            "decision_note": self.decision_note,
            "created_at": _iso(self.created_at),
        }