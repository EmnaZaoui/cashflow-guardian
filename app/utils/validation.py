from flask import request
from pydantic import ValidationError

from app.errors import ApiError


def parse_body(schema_cls):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("Corps JSON manquant ou invalide.", 400, "invalid_json")
    try:
        return schema_cls.model_validate(payload)
    except ValidationError as exc:
        details = [
            {"field": ".".join(str(p) for p in err["loc"]), "message": err["msg"]}
            for err in exc.errors()
        ]
        raise ApiError("Données invalides.", 422, "validation_error", details)