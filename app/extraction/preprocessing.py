"""Prétraitement OpenCV avant OCR (OpenCV n'est PAS un moteur OCR)."""
from dataclasses import dataclass, field

import cv2
import numpy as np

from app.extraction.errors import ExtractionError

MIN_SIDE, MAX_SIDE, MAX_UPSCALE = 1600, 3200, 3.0


@dataclass
class Preprocessed:
    gray: np.ndarray      # niveaux de gris nettoyés (pour les moteurs deep learning)
    binary: np.ndarray    # image binarisée (pour Tesseract)
    deskew_angle: float
    steps: list[str] = field(default_factory=list)


def decode_image(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ExtractionError("Image illisible ou corrompue.")
    return img


def _resize(img: np.ndarray):
    h, w = img.shape[:2]
    longest = max(h, w)
    if longest < MIN_SIDE:
        scale, interp = min(MAX_UPSCALE, MIN_SIDE / longest), cv2.INTER_CUBIC
    elif longest > MAX_SIDE:
        scale, interp = MAX_SIDE / longest, cv2.INTER_AREA
    else:
        return img, 1.0
    return cv2.resize(img, None, fx=scale, fy=scale, interpolation=interp), scale


def _rotate(img: np.ndarray, angle: float, border: int, interp=cv2.INTER_CUBIC) -> np.ndarray:
    h, w = img.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(
        img, matrix, (w, h), flags=interp, borderMode=cv2.BORDER_CONSTANT, borderValue=border
    )


def estimate_skew(gray: np.ndarray, max_angle: float = 15.0) -> float:
    """Angle (degrés) à appliquer pour redresser le texte.

    Méthode du profil de projection : quand les lignes sont horizontales, la somme des pixels
    par ligne varie fortement (variance maximale). Indépendant des conventions d'angle d'OpenCV.
    """
    h, w = gray.shape[:2]
    if max(h, w) > 800:
        scale = 800 / max(h, w)
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if cv2.countNonZero(bw) == 0:
        return 0.0

    def score(angle: float) -> float:
        rotated = _rotate(bw, angle, 0, cv2.INTER_NEAREST)
        return float(np.var(rotated.sum(axis=1, dtype=np.float64)))

    coarse = max(np.arange(-max_angle, max_angle + 0.01, 1.0), key=score)
    fine = max(np.arange(coarse - 1.0, coarse + 1.01, 0.25), key=score)
    return float(fine) if score(fine) > score(0.0) * 1.02 else 0.0


def preprocess(img: np.ndarray) -> Preprocessed:
    steps: list[str] = []
    img, scale = _resize(img)
    if scale != 1.0:
        steps.append(f"redimensionnement x{scale:.2f}")

    gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    steps.append("niveaux de gris")

    gray = cv2.fastNlMeansDenoising(gray, None, 7, 7, 15)
    steps.append("suppression du bruit")

    angle = estimate_skew(gray)
    if abs(angle) >= 0.3:
        gray = _rotate(gray, angle, 255)
        steps.append(f"correction d'inclinaison ({angle:+.2f}°)")

    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    steps.append("amélioration du contraste (CLAHE)")

    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 41, 15
    )
    steps.append("binarisation adaptative")
    return Preprocessed(gray=gray, binary=binary, deskew_angle=angle, steps=steps)