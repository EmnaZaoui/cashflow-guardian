import enum
import uuid

from sqlalchemy import Index, text

from app.extensions import db
from app.models.base import TimestampMixin, utcnow


class DocumentStatus(str, enum.Enum):
    UPLOADED = "UPLOADED"            # importé, en attente de traitement
    PROCESSING = "PROCESSING"        # extraction en cours (module 3)
    PENDING_REVIEW = "PENDING_REVIEW"  # extraction faite, vérification humaine nécessaire
    VALIDATED = "VALIDATED"          # données validées
    REJECTED = "REJECTED"            # rejeté par un utilisateur
    DUPLICATE = "DUPLICATE"          # déjà importé
    FAILED = "FAILED"                # échec technique du traitement


class DocumentType(str, enum.Enum):
    SUPPLIER_INVOICE = "SUPPLIER_INVOICE"
    CUSTOMER_INVOICE = "CUSTOMER_INVOICE"
    PAYMENT_RECEIPT = "PAYMENT_RECEIPT"
    BANK_STATEMENT = "BANK_STATEMENT"
    EXCEL_TRANSACTIONS = "EXCEL_TRANSACTIONS"
    EXPENSE_RECEIPT = "EXPENSE_RECEIPT"
    UNKNOWN = "UNKNOWN"


class FileKind(str, enum.Enum):
    PDF = "PDF"
    IMAGE = "IMAGE"
    EXCEL = "EXCEL"
    CSV = "CSV"


class Document(TimestampMixin, db.Model):
    __tablename__ = "documents"
    __table_args__ = (
        # Un seul document "original" par contenu et par entreprise.
        # Les doublons (statut DUPLICATE) sont exclus de l'unicité.
        Index(
            "uq_documents_company_sha256_original",
            "company_id",
            "sha256",
            unique=True,
            postgresql_where=text("status <> 'DUPLICATE'"),
            sqlite_where=text("status <> 'DUPLICATE'"),
        ),
        Index("ix_documents_company_status", "company_id", "status"),
        Index("ix_documents_company_created", "company_id", "created_at"),
    )

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    company_id = db.Column(
        db.Uuid, db.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    uploaded_by_id = db.Column(db.Uuid, db.ForeignKey("users.id", ondelete="SET NULL"))

    original_filename = db.Column(db.String(255), nullable=False)
    # Chemin relatif au dossier d'upload. NULL pour un doublon (fichier non re-stocké).
    storage_path = db.Column(db.String(500))
    mime_type = db.Column(db.String(100), nullable=False)
    file_kind = db.Column(db.String(10), nullable=False)
    size_bytes = db.Column(db.BigInteger, nullable=False)
    sha256 = db.Column(db.String(64), nullable=False)

    document_type = db.Column(db.String(30), nullable=False, default=DocumentType.UNKNOWN.value)
    status = db.Column(db.String(20), nullable=False, default=DocumentStatus.UPLOADED.value)
    status_reason = db.Column(db.Text)
    duplicate_of_id = db.Column(db.Uuid, db.ForeignKey("documents.id", ondelete="SET NULL"))

    # Renseignés par le module 3 (OCR / extraction)
    extracted_data = db.Column(db.JSON)
    extraction_confidence = db.Column(db.Numeric(5, 4))

    notes = db.Column(db.Text)
    reviewed_by_id = db.Column(db.Uuid, db.ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at = db.Column(db.DateTime(timezone=True))

    uploaded_by = db.relationship("User", foreign_keys=[uploaded_by_id], lazy="joined")
    events = db.relationship(
        "DocumentEvent",
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="DocumentEvent.id",
    )

    def to_dict(self, include_history: bool = False):
        data = {
            "id": str(self.id),
            "company_id": str(self.company_id),
            "original_filename": self.original_filename,
            "file_kind": self.file_kind,
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "document_type": self.document_type,
            "status": self.status,
            "status_reason": self.status_reason,
            "duplicate_of_id": str(self.duplicate_of_id) if self.duplicate_of_id else None,
            "extracted_data": self.extracted_data,
            "extraction_confidence": (
                float(self.extraction_confidence) if self.extraction_confidence is not None else None
            ),
            "notes": self.notes,
            "uploaded_by": (
                {
                    "id": str(self.uploaded_by.id),
                    "name": f"{self.uploaded_by.first_name} {self.uploaded_by.last_name}",
                }
                if self.uploaded_by
                else None
            ),
            "reviewed_by_id": str(self.reviewed_by_id) if self.reviewed_by_id else None,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_history:
            data["history"] = [e.to_dict() for e in self.events]
        return data


class DocumentEvent(db.Model):
    """Historique des changements de statut (audit)."""

    __tablename__ = "document_events"

    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(
        db.Uuid,
        db.ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(db.Uuid, db.ForeignKey("users.id", ondelete="SET NULL"))
    from_status = db.Column(db.String(20))
    to_status = db.Column(db.String(20), nullable=False)
    comment = db.Column(db.String(500))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    document = db.relationship("Document", back_populates="events")

    def to_dict(self):
        return {
            "from_status": self.from_status,
            "to_status": self.to_status,
            "comment": self.comment,
            "user_id": str(self.user_id) if self.user_id else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }