from flask import request
from pydantic import ValidationError

from app.errors import ApiError


def validate_payload(schema_cls, payload):
    """Valide un dict avec un modèle Pydantic ; erreurs au format API uniforme (422)."""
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
    return validate_payload(schema_cls, payload)


def parse_optional_body(schema_cls):
    """Corps JSON facultatif : un corps absent équivaut à {}."""
    payload = request.get_json(silent=True)
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise ApiError("Corps JSON invalide.", 400, "invalid_json")
    return validate_payload(schema_cls, payload)


def parse_form(schema_cls):
    """Valide les champs texte d'une requête multipart (les valeurs vides sont ignorées)."""
    payload = {k: v for k, v in request.form.to_dict().items() if v != ""}
    return validate_payload(schema_cls, payload)