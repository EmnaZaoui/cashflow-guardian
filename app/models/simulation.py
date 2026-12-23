import uuid

from app.extensions import db
from app.models.base import utcnow


def _iso(value):
    return value.isoformat() if value else None


class Simulation(db.Model):
    """Scénario sauvegardé : hypothèses (spec) et résultat figé à la date de calcul."""

    __tablename__ = "simulations"
    __table_args__ = (db.Index("ix_simulations_company_created", "company_id", "created_at"),)

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    name = db.Column(db.String(150), nullable=False)
    as_of = db.Column(db.Date, nullable=False)
    horizon_days = db.Column(db.Integer, nullable=False)
    spec = db.Column(db.JSON, nullable=False)
    result = db.Column(db.JSON, nullable=False)
    created_by_id = db.Column(db.Uuid, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    def to_dict(self, detail: bool = True):
        comparison = (self.result or {}).get("comparison") or {}
        data = {
            "id": str(self.id),
            "name": self.name,
            "as_of": _iso(self.as_of),
            "horizon_days": self.horizon_days,
            "verdict": comparison.get("verdict"),
            "min_balance_before": comparison.get("min_balance_before"),
            "min_balance_after": comparison.get("min_balance_after"),
            "created_by_id": str(self.created_by_id) if self.created_by_id else None,
            "created_at": _iso(self.created_at),
        }
        if detail:
            data["spec"] = self.spec
            data["result"] = {**(self.result or {}), "id": str(self.id), "saved": True, "name": self.name}
        return data