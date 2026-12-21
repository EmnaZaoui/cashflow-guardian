from flask import request
from pydantic import ValidationError

from app.errors import ApiError


def _validate(schema_cls, payload):
    try:
        return schema_cls.model_validate(payload)
    except ValidationError as exc:
        details = [
            {"field": ".".join(str(p) for p in err["loc"]), "message": err["msg"]}
            for err in exc.errors()
        ]
        raise ApiError("Données invalides.", 422, "validation_error", details)


def parse_body(schema_cls):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("Corps JSON manquant ou invalide.", 400, "invalid_json")
    return _validate(schema_cls, payload)


def parse_form(schema_cls):
    """Valide les champs texte d'une requête multipart (les valeurs vides sont ignorées)."""
    payload = {k: v for k, v in request.form.to_dict().items() if v != ""}
    return _validate(schema_cls, payload)