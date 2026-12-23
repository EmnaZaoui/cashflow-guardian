from app.errors import ApiError
from app.extensions import db
from app.models.treasury import RecurringFlow
from app.services.balance_service import d3
from app.utils.db import commit_or_conflict


def list_flows(company_id, active=None) -> list[RecurringFlow]:
    stmt = db.select(RecurringFlow).where(RecurringFlow.company_id == company_id)
    if active is not None:
        stmt = stmt.where(RecurringFlow.is_active.is_(active))
    return list(db.session.scalars(stmt.order_by(RecurringFlow.label)))


def get_flow_or_404(company_id, flow_id) -> RecurringFlow:
    flow = db.session.scalar(db.select(RecurringFlow).where(
        RecurringFlow.id == flow_id, RecurringFlow.company_id == company_id))
    if flow is None:
        raise ApiError("Flux récurrent introuvable.", 404, "not_found")
    return flow


def create_flow(company_id, data: dict) -> RecurringFlow:
    flow = RecurringFlow(company_id=company_id, **{**data, "amount": d3(data["amount"])})
    db.session.add(flow)
    commit_or_conflict()
    return flow


def update_flow(flow: RecurringFlow, data: dict) -> RecurringFlow:
    for field, value in data.items():
        setattr(flow, field, d3(value) if field == "amount" else value)
    if flow.end_date and flow.end_date < flow.start_date:
        db.session.rollback()
        raise ApiError("La date de fin est antérieure à la date de début.", 422, "invalid_dates")
    commit_or_conflict()
    return flow


def delete_flow(flow: RecurringFlow) -> None:
    db.session.delete(flow)
    commit_or_conflict()