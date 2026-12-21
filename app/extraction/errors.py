class ExtractionError(Exception):
    """Échec du traitement d'un document (message affichable à l'utilisateur)."""


class OcrUnavailable(ExtractionError):
    """Aucun moteur OCR utilisable."""


class LlmError(Exception):
    """Le LLM local n'a pas répondu correctement (non bloquant)."""