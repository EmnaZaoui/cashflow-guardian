from flask import Blueprint, current_app, jsonify, request, send_file

from app.errors import ApiError
from app.extensions import limiter
from app.models import Role
from app.models.document import DocumentStatus, DocumentType, FileKind
from app.schemas.document import DocumentUpdateSchema, RejectSchema, UploadParamsSchema
from app.utils.security import auth_required, current_user
from app.services import document_service, extraction_service, validation_service
from app.utils.validation import parse_body, parse_form, parse_optional_body
from app.schemas.validation import ValidateSchema


bp = Blueprint("documents", __name__, url_prefix="/api/v1/documents")

WRITERS = (Role.ADMIN, Role.FINANCIAL_MANAGER)


def _enum_arg(name, enum_cls):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return enum_cls(value.upper()).value
    except ValueError:
        allowed = ", ".join(e.value for e in enum_cls)
        raise ApiError(
            "Paramètre invalide.",
            422,
            "validation_error",
            [{"field": name, "message": f"Valeurs possibles : {allowed}"}],
        )


@bp.post("")
@limiter.limit("30 per minute")
@auth_required(*WRITERS)
def upload():
    params = parse_form(UploadParamsSchema)
    files = [
        f
        for f in request.files.getlist("files") + request.files.getlist("file")
        if f and f.filename
    ]
    if not files:
        raise ApiError("Aucun fichier reçu (champ multipart « files »).", 400, "no_file")
    max_files = current_app.config["MAX_FILES_PER_REQUEST"]
    if len(files) > max_files:
        raise ApiError(f"Maximum {max_files} fichiers par requête.", 400, "too_many_files")

    created, errors = document_service.upload_documents(
        current_user(), files, params.document_type
    )
    if not created:
        raise ApiError("Aucun document n'a pu être importé.", 422, "upload_failed", errors)

    for doc in created:
        if doc.status == DocumentStatus.UPLOADED.value:
            extraction_service.schedule(doc.id)  
    return jsonify({"items": [d.to_dict() for d in created], "errors": errors}), 201


@bp.get("")
@auth_required()
def list_documents():
    page = max(request.args.get("page", 1, type=int), 1)
    per_page = min(max(request.args.get("per_page", 20, type=int), 1), 100)
    pagination = document_service.list_documents(
        company_id=current_user().company_id,
        page=page,
        per_page=per_page,
        status=_enum_arg("status", DocumentStatus),
        document_type=_enum_arg("document_type", DocumentType),
        file_kind=_enum_arg("file_kind", FileKind),
        search=(request.args.get("search") or "").strip() or None,
    )
    return jsonify(
        {
            "items": [d.to_dict() for d in pagination.items],
            "page": pagination.page,
            "per_page": pagination.per_page,
            "total": pagination.total,
            "pages": pagination.pages,
        }
    )


@bp.get("/<uuid:doc_id>")
@auth_required()
def get_document(doc_id):
    doc = document_service.get_document_or_404(current_user().company_id, doc_id)
    return jsonify({"document": doc.to_dict(include_history=True)})


@bp.get("/<uuid:doc_id>/file")
@auth_required()
def download(doc_id):
    doc = document_service.get_document_or_404(current_user().company_id, doc_id)
    path = document_service.get_file_path(doc)
    wants_inline = request.args.get("inline", "").lower() in ("1", "true", "yes")
    inline = wants_inline and doc.file_kind in (FileKind.PDF.value, FileKind.IMAGE.value)

    response = send_file(
        path,
        mimetype=doc.mime_type,
        as_attachment=not inline,
        download_name=doc.original_filename,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@bp.patch("/<uuid:doc_id>")
@auth_required(*WRITERS)
def update_document(doc_id):
    doc = document_service.get_document_or_404(current_user().company_id, doc_id)
    data = parse_body(DocumentUpdateSchema)
    doc = document_service.update_document(doc, data.model_dump(exclude_unset=True))
    return jsonify({"document": doc.to_dict(include_history=True)})


@bp.post("/<uuid:doc_id>/validate")
@auth_required(*WRITERS)
def validate_document(doc_id):
    actor = current_user()
    doc = document_service.get_document_or_404(actor.company_id, doc_id)
    data = parse_optional_body(ValidateSchema)
    doc, report = validation_service.validate_document(actor, doc, data.confirm_warnings)
    return jsonify({"document": doc.to_dict(include_history=True), "report": report.to_dict()})


@bp.post("/<uuid:doc_id>/reject")
@auth_required(*WRITERS)
def reject_document(doc_id):
    actor = current_user()
    doc = document_service.get_document_or_404(actor.company_id, doc_id)
    data = parse_body(RejectSchema)
    doc = document_service.apply_action(actor, doc, "reject", data.reason)
    return jsonify({"document": doc.to_dict(include_history=True)})


@bp.post("/<uuid:doc_id>/reprocess")
@auth_required(*WRITERS)
def reprocess_document(doc_id):
    actor = current_user()
    doc = document_service.get_document_or_404(actor.company_id, doc_id)
    doc = document_service.apply_action(actor, doc, "reprocess")
    extraction_service.schedule(doc.id)
    return jsonify({"document": doc.to_dict(include_history=True)})


@bp.delete("/<uuid:doc_id>")
@auth_required(Role.ADMIN)
def delete_document(doc_id):
    doc = document_service.get_document_or_404(current_user().company_id, doc_id)
    document_service.delete_document(doc)
    return "", 204