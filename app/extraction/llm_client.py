"""Client Ollama (LLM 100 % local). Utilisé uniquement en secours, jamais comme décideur final."""
import json

import requests

from app.extraction.errors import LlmError
from app.extraction.settings import ExtractionSettings

MAX_CHARS = 6000

SYSTEM = (
    "You extract fields from the OCR text of financial documents from Tunisia (French or Arabic). "
    "Answer ONLY with a single JSON object. Use null when a field is absent. "
    "NEVER invent values: copy them exactly as they appear in the text. "
    "Dates must be ISO YYYY-MM-DD (the source uses day/month/year). "
    "Amounts must be plain numbers with a dot as decimal separator, without currency or spaces."
)

CLASSES = ("INVOICE", "PAYMENT_RECEIPT", "EXPENSE_RECEIPT", "BANK_STATEMENT", "UNKNOWN")


def chat_json(settings: ExtractionSettings, system: str, user: str) -> dict:
    try:
        response = requests.post(
            f"{settings.ollama_url.rstrip('/')}/api/chat",
            json={
                "model": settings.ollama_model,
                "stream": False,
                "format": "json",
                "keep_alive": "5m",
                "options": {"temperature": 0, "num_ctx": 4096},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            },
            timeout=(3, settings.ollama_timeout),
        )
        response.raise_for_status()
        data = json.loads(response.json()["message"]["content"])
    except (requests.RequestException, KeyError, ValueError) as exc:
        raise LlmError(str(exc)) from exc
    if not isinstance(data, dict):
        raise LlmError("Réponse JSON inattendue.")
    return data


def extract_fields(settings: ExtractionSettings, doc_type: str, text: str, wanted: dict[str, str]) -> dict:
    spec = "\n".join(f'- "{key}": {description}' for key, description in wanted.items())
    user = (
        f"Document type: {doc_type}\nExtract ONLY these fields:\n{spec}\n\n"
        f'Document text:\n"""\n{text[:MAX_CHARS]}\n"""'
    )
    return chat_json(settings, SYSTEM, user)


def classify_document(settings: ExtractionSettings, text: str) -> str | None:
    user = (
        f"Classify this document. Answer with JSON {{\"document_type\": X}} where X is one of: "
        f"{', '.join(CLASSES)}.\n\nDocument text:\n\"\"\"\n{text[:3000]}\n\"\"\""
    )
    value = str(chat_json(settings, SYSTEM, user).get("document_type", "")).upper().strip()
    return value if value in CLASSES and value != "UNKNOWN" else None