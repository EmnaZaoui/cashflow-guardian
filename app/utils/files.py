import io
import os
import zipfile
from dataclasses import dataclass

from app.errors import ApiError
from app.models.document import FileKind

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_UNZIPPED_BYTES = 200 * 1024 * 1024  


@dataclass(frozen=True)
class DetectedFile:
    kind: str
    extension: str  
    mime_type: str
    allowed_extensions: frozenset


_PDF = DetectedFile(FileKind.PDF.value, ".pdf", "application/pdf", frozenset({".pdf"}))
_PNG = DetectedFile(FileKind.IMAGE.value, ".png", "image/png", frozenset({".png"}))
_JPEG = DetectedFile(FileKind.IMAGE.value, ".jpg", "image/jpeg", frozenset({".jpg", ".jpeg"}))
_WEBP = DetectedFile(FileKind.IMAGE.value, ".webp", "image/webp", frozenset({".webp"}))
_TIFF = DetectedFile(FileKind.IMAGE.value, ".tiff", "image/tiff", frozenset({".tif", ".tiff"}))
_XLSX = DetectedFile(FileKind.EXCEL.value, ".xlsx", XLSX_MIME, frozenset({".xlsx"}))
_CSV = DetectedFile(FileKind.CSV.value, ".csv", "text/csv", frozenset({".csv"}))


def clean_filename(raw: str | None) -> str:
    """Nom d'affichage sûr (jamais utilisé comme chemin sur le disque)."""
    name = (raw or "").replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    if len(name) > 255:
        stem, ext = os.path.splitext(name)
        name = stem[: 255 - len(ext)] + ext
    return name or "document"


def _is_valid_xlsx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                return False
            if any(n.lower().endswith("vbaproject.bin") for n in names):
                return False  
            return sum(i.file_size for i in zf.infolist()) <= MAX_UNZIPPED_BYTES
    except zipfile.BadZipFile:
        return False


def _looks_like_text(data: bytes) -> bool:
    sample = data[:8192]
    if b"\x00" in sample:
        return False
    control = sum(1 for b in sample if b < 32 and b not in (9, 10, 13))
    return control <= len(sample) * 0.01


def _sniff(data: bytes, ext: str) -> DetectedFile | None:
    head = data[:16]
    if head.startswith(b"%PDF-"):
        return _PDF
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return _PNG
    if head.startswith(b"\xff\xd8\xff"):
        return _JPEG
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return _WEBP
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return _TIFF
    if head.startswith(b"PK\x03\x04"):
        return _XLSX if _is_valid_xlsx(data) else None
    if ext == ".csv" and _looks_like_text(data):
        return _CSV
    return None


def detect_file(filename: str, data: bytes) -> DetectedFile:
    """Identifie le VRAI type du fichier à partir de son contenu, puis vérifie l'extension."""
    if not data:
        raise ApiError("Le fichier est vide.", 422, "empty_file")
    ext = os.path.splitext(filename)[1].lower()
    detected = _sniff(data, ext)
    if detected is None:
        raise ApiError(
            "Type de fichier non supporté (PDF, PNG, JPEG, WEBP, TIFF, XLSX ou CSV attendus).",
            415,
            "unsupported_file_type",
        )
    if ext not in detected.allowed_extensions:
        raise ApiError(
            f"L'extension « {ext or 'aucune'} » ne correspond pas au contenu réel "
            f"du fichier ({detected.kind}).",
            422,
            "extension_mismatch",
        )
    return detected