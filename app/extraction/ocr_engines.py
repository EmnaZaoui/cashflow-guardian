"""Moteurs OCR interchangeables : Tesseract (léger, par défaut) et PaddleOCR (optionnel)."""
import logging
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass

import cv2
import numpy as np

from app.extraction.errors import OcrUnavailable
from app.extraction.settings import ExtractionSettings

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class OcrWord:
    text: str
    conf: float  # 0..1
    x0: float
    y0: float
    x1: float
    y1: float


class OcrEngine(ABC):
    name: str
    prefers_binary: bool

    @abstractmethod
    def read(self, image: np.ndarray) -> list[OcrWord]: ...


class TesseractEngine(OcrEngine):
    name = "tesseract"
    prefers_binary = True

    def __init__(self, lang: str, cmd: str | None, psm: int):
        import pytesseract

        if cmd:
            pytesseract.pytesseract.tesseract_cmd = cmd
        try:
            pytesseract.get_tesseract_version()
        except pytesseract.TesseractNotFoundError as exc:
            raise OcrUnavailable(
                "Tesseract est introuvable : installe-le et renseigne TESSERACT_CMD dans .env."
            ) from exc
        self._t = pytesseract
        self._lang = lang
        self._config = f"--oem 3 --psm {psm}"

    def read(self, image: np.ndarray) -> list[OcrWord]:
        try:
            data = self._t.image_to_data(
                image, lang=self._lang, config=self._config, output_type=self._t.Output.DICT
            )
        except self._t.TesseractError as exc:
            raise OcrUnavailable(
                f"Erreur Tesseract (langue « {self._lang} » installée ?) : {exc}"
            ) from exc
        words = []
        for i, text in enumerate(data["text"]):
            text = (text or "").strip()
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                continue
            if not text or conf < 0:
                continue
            x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
            words.append(OcrWord(text, conf / 100.0, x, y, x + w, y + h))
        return words


class PaddleEngine(OcrEngine):
    name = "paddleocr"
    prefers_binary = False

    def __init__(self, lang: str):
        from paddleocr import PaddleOCR  # ImportError si non installé

        try:  # PaddleOCR 3.x
            self._ocr = PaddleOCR(
                lang=lang,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
            )
        except Exception:  # PaddleOCR 2.x
            self._ocr = PaddleOCR(lang=lang, use_angle_cls=True, show_log=False)

    def read(self, image: np.ndarray) -> list[OcrWord]:
        if image.ndim == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        if hasattr(self._ocr, "predict"):
            return self._parse_v3(self._ocr.predict(image))
        return self._parse_v2(self._ocr.ocr(image, cls=True))

    @staticmethod
    def _box(poly):
        pts = np.asarray(poly, dtype=float).reshape(-1, 2)
        return pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()

    def _parse_v3(self, raw) -> list[OcrWord]:
        words = []
        for res in raw or []:
            try:
                texts, scores = res["rec_texts"], res["rec_scores"]
                polys = res["rec_polys"] if "rec_polys" in res else res["dt_polys"]
            except (KeyError, TypeError):
                continue
            for text, score, poly in zip(texts, scores, polys):
                if str(text).strip():
                    words.append(OcrWord(str(text).strip(), float(score), *self._box(poly)))
        return words

    def _parse_v2(self, raw) -> list[OcrWord]:
        words = []
        for page in raw or []:
            for item in page or []:
                box, (text, score) = item
                if str(text).strip():
                    words.append(OcrWord(str(text).strip(), float(score), *self._box(box)))
        return words


_cache: dict[tuple, OcrEngine] = {}
_lock = threading.Lock()


def _build(name: str, s: ExtractionSettings) -> OcrEngine:
    if name == "tesseract":
        return TesseractEngine(s.tesseract_lang, s.tesseract_cmd, s.tesseract_psm)
    if name in ("paddle", "paddleocr"):
        return PaddleEngine(s.paddle_lang)
    raise OcrUnavailable(f"Moteur OCR inconnu : {name}")


def get_engine(settings: ExtractionSettings) -> OcrEngine:
    wanted = settings.ocr_engine.lower()
    order = ["paddle", "tesseract"] if wanted == "auto" else [wanted]
    errors = []
    for name in order:
        key = (name, settings.tesseract_cmd, settings.tesseract_lang, settings.tesseract_psm,
               settings.paddle_lang)
        with _lock:
            if key in _cache:
                return _cache[key]
        try:
            engine = _build(name, settings)
        except Exception as exc:  
            errors.append(f"{name}: {exc}")
            log.info("Moteur OCR %s indisponible : %s", name, exc)
            continue
        with _lock:
            _cache[key] = engine
        return engine
    raise OcrUnavailable("Aucun moteur OCR disponible. " + " | ".join(errors))