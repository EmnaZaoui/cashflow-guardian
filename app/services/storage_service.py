import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app

from app.errors import ApiError


def _root() -> Path:
    return Path(current_app.config["UPLOAD_FOLDER"]).resolve()


def absolute_path(relative_path: str) -> Path:
    """Convertit un chemin relatif en chemin absolu, en garantissant qu'il reste dans le dossier d'upload."""
    root = _root()
    path = (root / relative_path).resolve()
    if not path.is_relative_to(root):
        raise ApiError("Chemin de fichier invalide.", 500, "invalid_path")
    return path


def save(company_id, extension: str, data: bytes) -> str:
    """Écrit le fichier de façon atomique et renvoie son chemin relatif (stocké en base)."""
    now = datetime.now(timezone.utc)
    relative = Path(str(company_id)) / f"{now:%Y}" / f"{now:%m}" / f"{uuid.uuid4().hex}{extension}"
    target = absolute_path(relative.as_posix())
    target.parent.mkdir(parents=True, exist_ok=True)

    tmp = target.with_name(target.name + ".part")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, target)
    return relative.as_posix()


def delete(relative_path: str | None) -> None:
    if not relative_path:
        return
    try:
        absolute_path(relative_path).unlink(missing_ok=True)
    except OSError:
        current_app.logger.warning("Impossible de supprimer le fichier %s", relative_path)