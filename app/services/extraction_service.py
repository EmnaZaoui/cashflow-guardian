"""Orchestration : traitement d'un document en base (verrou atomique, statuts, historique)."""
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal

from flask import current_app

from app.extensions import db
from app.extraction.errors import ExtractionError
from app.extraction.pipeline import ExtractionRequest, run_extraction
from app.extraction.settings import ExtractionSettings
from app.models import Company, Document, DocumentEvent
from app.models.base import utcnow
from app.models.document import DocumentStatus as S
from app.services import storage_service

log = logging.getLogger(__name__)

_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            workers = max(int(current_app.config.get("EXTRACTION_WORKERS", 1)), 1)
            _executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="extraction")
        return _executor


def schedule(doc_id) -> None:
    """Lance l'extraction d'un document (no-op si EXTRACTION_AUTO=false)."""
    if not current_app.config.get("EXTRACTION_AUTO", True):
        return
    if not current_app.config.get("EXTRACTION_ASYNC", True):
        process_document(doc_id)
        return

    app = current_app._get_current_object()

    def job():
        with app.app_context():
            process_document(doc_id)

    _get_executor().submit(job)


# --------------------------------------------------------------------------- étapes internes
def _claim(doc_id: uuid.UUID) -> bool:
    """Passe UPLOADED -> PROCESSING de façon atomique : un document n'est traité qu'une fois."""
    result = db.session.execute(
        db.update(Document)
        .where(Document.id == doc_id, Document.status == S.UPLOADED.value)
        .values(status=S.PROCESSING.value, status_reason=None, updated_at=utcnow())
    )
    if result.rowcount != 1:
        db.session.rollback()
        return False
    db.session.add(DocumentEvent(
        document_id=doc_id, from_status=S.UPLOADED.value, to_status=S.PROCESSING.value,
        comment="Extraction démarrée.",
    ))
    db.session.commit()
    return True


def _fail(doc_id: uuid.UUID, message: str) -> str | None:
    db.session.rollback()
    doc = db.session.get(Document, doc_id)
    if doc is None:
        return None
    doc.status = S.FAILED.value
    doc.status_reason = message[:2000]
    db.session.add(DocumentEvent(
        document_id=doc_id, from_status=S.PROCESSING.value, to_status=S.FAILED.value,
        comment=message[:500],
    ))
    db.session.commit()
    return S.FAILED.value


def _succeed(doc_id: uuid.UUID, result) -> str | None:
    doc = db.session.get(Document, doc_id)
    if doc is None:  # supprimé pendant le traitement
        db.session.rollback()
        return None
    warnings = result.meta.get("warnings", [])
    doc.document_type = result.document_type
    doc.extracted_data = {**result.data, "_meta": result.meta}
    doc.extraction_confidence = Decimal(str(result.confidence))
    doc.status = S.PENDING_REVIEW.value
    doc.status_reason = ("; ".join(warnings)[:2000]) or None
    db.session.add(DocumentEvent(
        document_id=doc_id, from_status=S.PROCESSING.value, to_status=S.PENDING_REVIEW.value,
        comment=f"Extraction terminée (confiance {result.confidence:.0%}).",
    ))
    db.session.commit()
    return S.PENDING_REVIEW.value


# --------------------------------------------------------------------------- API du service
def process_document(doc_id) -> str | None:
    """Traite un document UPLOADED. Ne lève jamais : renvoie le nouveau statut (ou None)."""
    doc_id = uuid.UUID(str(doc_id))
    try:
        if not _claim(doc_id):
            return None

        doc = db.session.get(Document, doc_id)
        company = db.session.get(Company, doc.company_id)
        if not doc.storage_path:
            return _fail(doc_id, "Fichier original introuvable.")
        path = storage_service.absolute_path(doc.storage_path)
        if not path.is_file():
            return _fail(doc_id, "Fichier original introuvable sur le disque.")

        request = ExtractionRequest(
            path=path,
            file_kind=doc.file_kind,
            document_type=doc.document_type,
            company_name=company.name,
            company_tax_id=company.tax_id,
            currency=company.settings.currency if company.settings else "TND",
        )
        settings = ExtractionSettings.from_mapping(current_app.config)
        db.session.commit()  # libère la connexion pendant l'OCR (traitement long)

        result = run_extraction(request, settings)
        return _succeed(doc_id, result)
    except ExtractionError as exc:
        return _fail(doc_id, str(exc))
    except Exception:  # noqa: BLE001
        log.exception("Échec inattendu de l'extraction du document %s", doc_id)
        return _fail(doc_id, "Erreur technique pendant l'extraction (voir les logs du serveur).")


def reset_stale(minutes: int = 30) -> int:
    """Remet en attente les documents restés en PROCESSING (serveur arrêté pendant un traitement)."""
    cutoff = utcnow() - timedelta(minutes=minutes)
    result = db.session.execute(
        db.update(Document)
        .where(Document.status == S.PROCESSING.value, Document.updated_at < cutoff)
        .values(status=S.UPLOADED.value, status_reason="Traitement interrompu : remis en attente.")
    )
    db.session.commit()
    return result.rowcount


def pending_ids() -> list[uuid.UUID]:
    return list(db.session.scalars(
        db.select(Document.id).where(Document.status == S.UPLOADED.value).order_by(Document.created_at)
    ))