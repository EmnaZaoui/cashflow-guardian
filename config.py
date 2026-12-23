import os
import tempfile
from datetime import timedelta

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
_MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "10"))
_MAX_FILES = int(os.getenv("MAX_FILES_PER_REQUEST", "10"))


def _env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, "1" if default else "0").strip().lower() in ("1", "true", "yes", "on")


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(minutes=int(os.getenv("JWT_ACCESS_MINUTES", "30")))
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=int(os.getenv("JWT_REFRESH_DAYS", "7")))

    CORS_ORIGINS = [
        o.strip()
        for o in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
        if o.strip()
    ]

    RATELIMIT_STORAGE_URI = "memory://"
    RATELIMIT_HEADERS_ENABLED = True

    # --- Module 2 : documents ---
    UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER") or os.path.join(BASE_DIR, "uploads")
    MAX_UPLOAD_MB = _MAX_UPLOAD_MB
    MAX_FILES_PER_REQUEST = _MAX_FILES
    MAX_CONTENT_LENGTH = (_MAX_UPLOAD_MB * _MAX_FILES + 1) * 1024 * 1024

    # --- Module 3 : extraction ---
    EXTRACTION_AUTO = _env_bool("EXTRACTION_AUTO", True)      # lancer l'extraction après l'import
    EXTRACTION_ASYNC = _env_bool("EXTRACTION_ASYNC", True)    # en arrière-plan (thread)
    EXTRACTION_WORKERS = int(os.getenv("EXTRACTION_WORKERS", "1"))
    OCR_ENGINE = os.getenv("OCR_ENGINE", "auto")              # auto | tesseract | paddle
    TESSERACT_CMD = os.getenv("TESSERACT_CMD") or None
    TESSERACT_LANG = os.getenv("TESSERACT_LANG", "fra+eng")
    TESSERACT_PSM = int(os.getenv("TESSERACT_PSM", "6"))
    PADDLE_LANG = os.getenv("PADDLE_LANG", "fr")
    OCR_PDF_DPI = int(os.getenv("OCR_PDF_DPI", "250"))
    OCR_MAX_PDF_PAGES = int(os.getenv("OCR_MAX_PDF_PAGES", "5"))
    OLLAMA_ENABLED = _env_bool("OLLAMA_ENABLED", False)
    OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
    OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
    OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "180"))
    LLM_CONFIDENCE_THRESHOLD = float(os.getenv("LLM_CONFIDENCE_THRESHOLD", "0.75"))
    
    # --- Module 4 : validation (seuils des contrôles qualité) ---
    VALIDATION_MAX_AMOUNT = float(os.getenv("VALIDATION_MAX_AMOUNT", "1000000"))
    VALIDATION_ANOMALY_FACTOR = float(os.getenv("VALIDATION_ANOMALY_FACTOR", "5"))
    VALIDATION_MIN_CONFIDENCE = float(os.getenv("VALIDATION_MIN_CONFIDENCE", "0.6"))
    VALIDATION_MAX_DUE_DAYS = int(os.getenv("VALIDATION_MAX_DUE_DAYS", "365"))
    VALIDATION_MAX_AGE_DAYS = int(os.getenv("VALIDATION_MAX_AGE_DAYS", "730"))
    VALIDATION_FUTURE_DAYS = int(os.getenv("VALIDATION_FUTURE_DAYS", "7"))

    # --- Module 6 : détection des risques ---
    RISK_STRESS_DELAY_DAYS = int(os.getenv("RISK_STRESS_DELAY_DAYS", "15"))
    RISK_CONCENTRATION_MEDIUM = float(os.getenv("RISK_CONCENTRATION_MEDIUM", "0.40"))
    RISK_CONCENTRATION_HIGH = float(os.getenv("RISK_CONCENTRATION_HIGH", "0.60"))
    RISK_CLUSTER_WINDOW_DAYS = int(os.getenv("RISK_CLUSTER_WINDOW_DAYS", "7"))
    RISK_EXPENSE_RATIO_MEDIUM = float(os.getenv("RISK_EXPENSE_RATIO_MEDIUM", "1.5"))
    RISK_EXPENSE_RATIO_HIGH = float(os.getenv("RISK_EXPENSE_RATIO_HIGH", "2.0"))
    RISK_EXPENSE_MIN_INCREASE = float(os.getenv("RISK_EXPENSE_MIN_INCREASE", "500"))
    RISK_DEVIATION_MEDIUM = float(os.getenv("RISK_DEVIATION_MEDIUM", "0.20"))
    RISK_DEVIATION_HIGH = float(os.getenv("RISK_DEVIATION_HIGH", "0.40"))
    RISK_EXPLAIN_ASYNC = _env_bool("RISK_EXPLAIN_ASYNC", True)

    # --- Module 7 : simulation et recommandations ---
    RECO_SUPPLIER_DELAY_DAYS = int(os.getenv("RECO_SUPPLIER_DELAY_DAYS", "30"))
    RECO_DEFER_DAYS = int(os.getenv("RECO_DEFER_DAYS", "30"))
    RECO_MAX_COLLECT = int(os.getenv("RECO_MAX_COLLECT", "3"))
    RECO_MAX_SUPPLIER = int(os.getenv("RECO_MAX_SUPPLIER", "3"))
    RECO_MAX_DEFER = int(os.getenv("RECO_MAX_DEFER", "2"))
    RECO_EXPLAIN_ASYNC = _env_bool("RECO_EXPLAIN_ASYNC", True)


class TestingConfig(Config):
    TESTING = True
    SECRET_KEY = "test-secret-key-test-secret-key-0123456789"
    JWT_SECRET_KEY = "test-jwt-secret-key-test-jwt-secret-0123456789"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    RATELIMIT_ENABLED = False
    UPLOAD_FOLDER = os.path.join(tempfile.gettempdir(), "cashflow_guardian_tests")
    EXTRACTION_AUTO = False     
    EXTRACTION_ASYNC = False
    OLLAMA_ENABLED = False
    OCR_ENGINE = "tesseract"
    RISK_EXPLAIN_ASYNC = False   
    RECO_EXPLAIN_ASYNC = False   