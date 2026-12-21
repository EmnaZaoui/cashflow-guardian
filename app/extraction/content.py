"""Lecture du contenu textuel : PDF (natif ou OCR page par page) et images."""
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app.extraction.errors import ExtractionError
from app.extraction.ocr_engines import OcrWord, get_engine
from app.extraction.preprocessing import decode_image, preprocess
from app.extraction.settings import ExtractionSettings


@dataclass
class RawContent:
    lines: list[str]
    source: str                 # pdf_text | ocr | mixed
    text_confidence: float      # 0..1 (1.0 pour un PDF natif)
    engine: str | None = None
    pages: int = 1
    warnings: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def words_to_lines(words: list[OcrWord]) -> list[str]:
    """Reconstruit les lignes à partir des coordonnées. Les colonnes éloignées sont séparées par
    deux espaces, ce qui garde « Total HT    4 000 DT » sur une seule ligne."""
    if not words:
        return []
    heights = sorted(max(w.y1 - w.y0, 1.0) for w in words)
    med = heights[len(heights) // 2]
    tol = med * 0.6

    rows: list[list] = []  # [y_centre, [mots]]
    for w in sorted(words, key=lambda w: (w.y0 + w.y1) / 2):
        yc = (w.y0 + w.y1) / 2
        if rows and abs(yc - rows[-1][0]) <= tol:
            row = rows[-1]
            row[1].append(w)
            row[0] += (yc - row[0]) / len(row[1])
        else:
            rows.append([yc, [w]])

    lines = []
    for _, row_words in rows:
        row_words.sort(key=lambda w: w.x0)
        parts = [row_words[0].text]
        for prev, cur in zip(row_words, row_words[1:]):
            parts.append(("  " if cur.x0 - prev.x1 > med else " ") + cur.text)
        line = "".join(parts).strip()
        if line:
            lines.append(line)
    return lines


def ocr_image(img: np.ndarray, settings: ExtractionSettings):
    """Prétraitement OpenCV puis OCR. Renvoie (lignes, confiance moyenne, moteur, étapes)."""
    engine = get_engine(settings)
    pre = preprocess(img)
    words = engine.read(pre.binary if engine.prefers_binary else pre.gray)
    if not words:
        return [], 0.0, engine.name, pre.steps
    conf = sum(w.conf for w in words) / len(words)
    return words_to_lines(words), conf, engine.name, pre.steps


def _fitz():
    try:
        import pymupdf as fitz
    except ImportError:  # anciennes versions de PyMuPDF
        import fitz
    return fitz


def read_pdf(path: Path, settings: ExtractionSettings) -> RawContent:
    fitz = _fitz()
    try:
        doc = fitz.open(str(path))
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError("PDF illisible ou corrompu.") from exc

    with doc:
        if doc.needs_pass:
            raise ExtractionError("PDF protégé par mot de passe.")
        if doc.page_count == 0:
            raise ExtractionError("PDF sans page.")

        lines, confs, sources, warnings, steps = [], [], set(), [], []
        engine_name, ocr_pages = None, 0
        for number, page in enumerate(doc, start=1):
            words = [OcrWord(w[4], 1.0, w[0], w[1], w[2], w[3]) for w in page.get_text("words")]
            page_lines = words_to_lines(words)
            if sum(len(line) for line in page_lines) >= settings.min_native_chars_per_page:
                lines += page_lines
                confs.append(1.0)
                sources.add("pdf_text")
                continue

            # Page sans texte exploitable (scan) : OCR
            if ocr_pages >= settings.max_pdf_pages:
                warnings.append(f"Page {number} ignorée (limite de {settings.max_pdf_pages} pages OCR).")
                continue
            ocr_pages += 1
            pix = page.get_pixmap(dpi=settings.pdf_dpi, colorspace=fitz.csRGB, alpha=False)
            rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
            bgr = np.ascontiguousarray(rgb[:, :, ::-1])
            page_lines, conf, engine_name, steps = ocr_image(bgr, settings)
            lines += page_lines
            confs.append(conf)
            sources.add("ocr")

    if not lines:
        raise ExtractionError("Aucun texte exploitable dans le document.")
    source = sources.pop() if len(sources) == 1 else "mixed"
    return RawContent(
        lines=lines, source=source, text_confidence=sum(confs) / len(confs),
        engine=engine_name, pages=len(confs), warnings=warnings, steps=steps,
    )


def read_image(path: Path, settings: ExtractionSettings) -> RawContent:
    img = decode_image(path.read_bytes())  
    lines, conf, engine_name, steps = ocr_image(img, settings)
    if not lines:
        raise ExtractionError("Aucun texte détecté dans l'image.")
    return RawContent(lines=lines, source="ocr", text_confidence=conf, engine=engine_name, steps=steps)