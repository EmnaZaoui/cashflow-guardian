import hashlib
from pathlib import Path

from flask import current_app
from sqlalchemy.exc import IntegrityError

from app.errors import ApiError
from app.extensions import db
from app.models import Document, DocumentEvent
from app.models.base import utcnow
from app.models.document import DocumentStatus as S
from app.models.document import DocumentType, FileKind
from app.services import storage_service
from app.utils.db import commit_or_conflict
from app.utils.files import clean_filename, detect_file

# action -> (statuts de départ autorisés, statut d'arrivée)
_ACTIONS = {
    "validate": ({S.PENDING_REVIEW.value}, S.VALIDATED.value),
    "reject": ({S.UPLOADED.value, S.PENDING_REVIEW.value, S.FAILED.value}, S.REJECTED.value),
    "reprocess": (
        {S.UPLOADED.value, S.PENDING_REVIEW.value, S.REJECTED.value, S.FAILED.value},
        S.UPLOADED.value,
    ),
}


# --------------------------------------------------------------------------- helpers
def _add_event(doc: Document, user_id, from_status, to_status, comment=None) -> None:
    doc.events.append(
        DocumentEvent(
            user_id=user_id,
            from_status=from_status,
            to_status=to_status,
            comment=(comment or None) and comment[:500],
        )
    )


def _check_type_compatibility(document_type: str, file_kind: str) -> None:
    if document_type == DocumentType.EXCEL_TRANSACTIONS.value and file_kind not in (
        FileKind.EXCEL.value,
        FileKind.CSV.value,
    ):
        raise ApiError(
            "Le type EXCEL_TRANSACTIONS exige un fichier Excel ou CSV.", 422, "type_incompatible"
        )


def _find_original(company_id, sha256: str) -> Document | None:
    return db.session.scalar(
        db.select(Document).where(
            Document.company_id == company_id,
            Document.sha256 == sha256,
            Document.status != S.DUPLICATE.value,
        )
    )


def _record_duplicate(user, original: Document, common: dict) -> Document:
    reason = f"Doublon exact du document « {original.original_filename} »."
    doc = Document(
        **common,
        storage_path=None,  # on ne stocke pas deux fois le même fichier
        status=S.DUPLICATE.value,
        status_reason=reason,
        duplicate_of_id=original.id,
    )
    _add_event(doc, user.id, None, S.DUPLICATE.value, reason)
    db.session.add(doc)
    commit_or_conflict()
    return doc


# --------------------------------------------------------------------------- import
def _ingest_one(user, file_storage, document_type: str) -> Document:
    filename = clean_filename(file_storage.filename)
    max_bytes = int(current_app.config["MAX_UPLOAD_MB"] * 1024 * 1024)

    data = file_storage.stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ApiError(
            f"Fichier trop volumineux (maximum {current_app.config['MAX_UPLOAD_MB']} Mo).",
            413,
            "file_too_large",
        )

    detected = detect_file(filename, data)
    _check_type_compatibility(document_type, detected.kind)

    sha256 = hashlib.sha256(data).hexdigest()
    common = dict(
        company_id=user.company_id,
        uploaded_by_id=user.id,
        original_filename=filename,
        mime_type=detected.mime_type,
        file_kind=detected.kind,
        size_bytes=len(data),
        sha256=sha256,
        document_type=document_type,
    )

    original = _find_original(user.company_id, sha256)
    if original:
        return _record_duplicate(user, original, common)

    relative_path = storage_service.save(user.company_id, detected.extension, data)
    doc = Document(**common, storage_path=relative_path, status=S.UPLOADED.value)
    _add_event(doc, user.id, None, S.UPLOADED.value, "Document importé.")
    db.session.add(doc)
    try:
        db.session.commit()
    except IntegrityError:
        # Import simultané du même fichier : l'index unique nous a protégés
        db.session.rollback()
        storage_service.delete(relative_path)
        original = _find_original(user.company_id, sha256)
        if original:
            return _record_duplicate(user, original, common)
        raise ApiError("Impossible d'enregistrer le document.", 409, "conflict")
    except Exception:
        db.session.rollback()
        storage_service.delete(relative_path)
        raise
    return doc


def upload_documents(user, files, document_type) -> tuple[list[Document], list[dict]]:
    document_type = DocumentType(document_type).value
    created, errors = [], []
    for file_storage in files:
        try:
            created.append(_ingest_one(user, file_storage, document_type))
        except ApiError as exc:
            errors.append(
                {
                    "filename": clean_filename(file_storage.filename),
                    "code": exc.code,
                    "message": exc.message,
                }
            )
    return created, errors


# --------------------------------------------------------------------------- lecture
def list_documents(
    company_id, page, per_page, status=None, document_type=None, file_kind=None, search=None
):
    # company_id vient TOUJOURS de l'utilisateur authentifié : isolation des données
    stmt = db.select(Document).where(Document.company_id == company_id)
    if status:
        stmt = stmt.where(Document.status == status)
    if document_type:
        stmt = stmt.where(Document.document_type == document_type)
    if file_kind:
        stmt = stmt.where(Document.file_kind == file_kind)
    if search:
        stmt = stmt.where(Document.original_filename.icontains(search, autoescape=True))
    stmt = stmt.order_by(Document.created_at.desc())
    return db.paginate(stmt, page=page, per_page=per_page, max_per_page=100, error_out=False)


def get_document_or_404(company_id, doc_id) -> Document:
    doc = db.session.scalar(
        db.select(Document).where(Document.id == doc_id, Document.company_id == company_id)
    )
    if doc is None:
        # 404 (et non 403) : on ne révèle pas l'existence d'un document d'une autre entreprise
        raise ApiError("Document introuvable.", 404, "not_found")
    return doc


def get_file_path(doc: Document) -> Path:
    """Chemin du fichier original (pour un doublon : celui du document d'origine)."""
    source = doc
    if doc.status == S.DUPLICATE.value:
        source = db.session.get(Document, doc.duplicate_of_id) if doc.duplicate_of_id else None
    if source is None or source.company_id != doc.company_id or not source.storage_path:
        raise ApiError("Fichier introuvable.", 404, "file_missing")
    path = storage_service.absolute_path(source.storage_path)
    if not path.is_file():
        raise ApiError("Fichier introuvable sur le disque.", 404, "file_missing")
    return path


# --------------------------------------------------------------------------- modification
def update_document(doc: Document, data: dict) -> Document:
    if doc.status == S.VALIDATED.value:
        raise ApiError("Un document validé ne peut plus être modifié.", 409, "document_locked")
    if "document_type" in data:
        _check_type_compatibility(data["document_type"], doc.file_kind)
    for field, value in data.items():
        setattr(doc, field, value)
    commit_or_conflict()
    return doc


def apply_action(actor, doc: Document, action: str, reason: str | None = None) -> Document:
    allowed_from, target = _ACTIONS[action]
    if doc.status not in allowed_from:
        raise ApiError(
            f"Action impossible depuis le statut {doc.status}.", 409, "invalid_status_transition"
        )

    previous = doc.status
    doc.status = target
    if action == "validate":
        doc.reviewed_by_id, doc.reviewed_at, doc.status_reason = actor.id, utcnow(), None
    elif action == "reject":
        doc.reviewed_by_id, doc.reviewed_at, doc.status_reason = actor.id, utcnow(), reason
    else:  # reprocess
        doc.reviewed_by_id, doc.reviewed_at, doc.status_reason = None, None, None

    _add_event(doc, actor.id, previous, target, reason)
    commit_or_conflict()
    return doc


def delete_document(doc: Document) -> None:
    if doc.status == S.VALIDATED.value:
        raise ApiError("Un document validé ne peut pas être supprimé.", 409, "document_locked")

    paths = [doc.storage_path]
    # Supprimer un original supprime aussi ses doublons (ils n'ont pas de fichier propre)
    duplicates = db.session.scalars(db.select(Document).where(Document.duplicate_of_id == doc.id))
    for duplicate in duplicates.all():
        db.session.delete(duplicate)
    db.session.flush()
    db.session.delete(doc)
    commit_or_conflict()

    for path in paths:
        storage_service.delete(path)