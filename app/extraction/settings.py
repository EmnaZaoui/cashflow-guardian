from dataclasses import dataclass


@dataclass(frozen=True)
class ExtractionSettings:
    """Paramètres du pipeline. Le paquet `extraction` ne dépend pas de Flask : il reste testable seul."""

    ocr_engine: str = "auto"
    tesseract_cmd: str | None = None
    tesseract_lang: str = "fra+eng"
    tesseract_psm: int = 6
    paddle_lang: str = "fr"
    pdf_dpi: int = 250
    max_pdf_pages: int = 5
    min_native_chars_per_page: int = 40
    ollama_enabled: bool = False
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_timeout: int = 180
    llm_threshold: float = 0.75

    @classmethod
    def from_mapping(cls, cfg) -> "ExtractionSettings":
        return cls(
            ocr_engine=cfg.get("OCR_ENGINE", "auto"),
            tesseract_cmd=cfg.get("TESSERACT_CMD") or None,
            tesseract_lang=cfg.get("TESSERACT_LANG", "fra+eng"),
            tesseract_psm=int(cfg.get("TESSERACT_PSM", 6)),
            paddle_lang=cfg.get("PADDLE_LANG", "fr"),
            pdf_dpi=int(cfg.get("OCR_PDF_DPI", 250)),
            max_pdf_pages=int(cfg.get("OCR_MAX_PDF_PAGES", 5)),
            ollama_enabled=bool(cfg.get("OLLAMA_ENABLED", False)),
            ollama_url=cfg.get("OLLAMA_URL", "http://localhost:11434"),
            ollama_model=cfg.get("OLLAMA_MODEL", "qwen2.5:3b"),
            ollama_timeout=int(cfg.get("OLLAMA_TIMEOUT", 180)),
            llm_threshold=float(cfg.get("LLM_CONFIDENCE_THRESHOLD", 0.75)),
        )