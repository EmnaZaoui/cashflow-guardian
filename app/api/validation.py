from flask import Blueprint, jsonify

from app.models import Role
from app.schemas.validation import DuplicateSchema, ExtractedDataUpdateSchema, ReopenSchema
from app.services import document_service, validation_service
from app.utils.security import auth_required, current_user
from app.utils.validation import parse_body, parse_optional_body

bp = Blueprint("validation", __name__, url_prefix="/api/v1/documents")

WRITERS = (Role.ADMIN, Role.FINANCIAL_MANAGER)


@bp.get("/<uuid:doc_id>/checks")
@auth_required()
def checks(doc_id):
    doc = document_service.get_document_or_404(current_user().company_id, doc_id)
    report = validation_service.get_report(doc)
    return jsonify({"document_id": str(doc.id), "status": doc.status, "report": report.to_dict()})


@bp.patch("/<uuid:doc_id>/extracted-data")
@auth_required(*WRITERS)
def correct(doc_id):
    actor = current_user()
    doc = document_service.get_document_or_404(actor.company_id, doc_id)
    payload = parse_body(ExtractedDataUpdateSchema)
    doc = validation_service.correct_data(actor, doc, payload)
    report = validation_service.get_report(doc)
    return jsonify({"document": doc.to_dict(include_history=True), "report": report.to_dict()})


@bp.post("/<uuid:doc_id>/mark-duplicate")
@auth_required(*WRITERS)
def mark_duplicate(doc_id):
    actor = current_user()
    doc = document_service.get_document_or_404(actor.company_id, doc_id)
    data = parse_optional_body(DuplicateSchema)
    doc = validation_service.mark_duplicate(actor, doc, data.duplicate_of_id, data.reason)
    return jsonify({"document": doc.to_dict(include_history=True)})


@bp.post("/<uuid:doc_id>/reopen")
@auth_required(*WRITERS)
def reopen(doc_id):
    actor = current_user()
    doc = document_service.get_document_or_404(actor.company_id, doc_id)
    data = parse_body(ReopenSchema)
    doc = validation_service.reopen(actor, doc, data.reason)
    return jsonify({"document": doc.to_dict(include_history=True)})