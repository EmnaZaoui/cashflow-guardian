from flask import jsonify
from werkzeug.exceptions import HTTPException

from app.extensions import jwt


class ApiError(Exception):
    """Erreur métier renvoyée au client au format JSON uniforme."""

    def __init__(self, message, status_code=400, code="bad_request", details=None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details


def _json_error(message, status_code, code, details=None):
    body = {"error": {"code": code, "message": message}}
    if details:
        body["error"]["details"] = details
    return jsonify(body), status_code


def register_error_handlers(app):
    @app.errorhandler(ApiError)
    def handle_api_error(exc):
        return _json_error(exc.message, exc.status_code, exc.code, exc.details)

    @app.errorhandler(HTTPException)
    def handle_http_exception(exc):
        return _json_error(exc.description, exc.code, (exc.name or "error").lower().replace(" ", "_"))

    @app.errorhandler(Exception)
    def handle_unexpected(exc):
        app.logger.exception("Erreur inattendue : %s", exc)
        return _json_error("Erreur interne du serveur.", 500, "internal_error")


def register_jwt_handlers():
    @jwt.unauthorized_loader
    def missing_token(_reason):
        return _json_error("Authentification requise.", 401, "unauthorized")

    @jwt.invalid_token_loader
    def invalid_token(_reason):
        return _json_error("Token invalide.", 401, "invalid_token")

    @jwt.expired_token_loader
    def expired_token(_header, _payload):
        return _json_error("Token expiré.", 401, "token_expired")