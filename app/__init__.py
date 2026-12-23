import os

from flask import Flask, jsonify
from sqlalchemy import text

from config import Config
from app.errors import register_error_handlers, register_jwt_handlers
from app.extensions import cors, db, jwt, limiter, migrate


def _check_config(app):
    for key in ("SECRET_KEY", "JWT_SECRET_KEY", "SQLALCHEMY_DATABASE_URI"):
        if not app.config.get(key):
            raise RuntimeError(f"Configuration manquante : {key} (vérifie ton fichier .env)")


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    _check_config(app)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    limiter.init_app(app)
    cors.init_app(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})

    from app import models  

    register_jwt_handlers()
    register_error_handlers(app)

    from app.api.auth import bp as auth_bp
    from app.api.company import bp as company_bp
    from app.api.documents import bp as documents_bp
    from app.api.users import bp as users_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(company_bp)
    app.register_blueprint(users_bp)
    app.register_blueprint(documents_bp)
    
    from app.api.ledger import bp as ledger_bp
    from app.api.validation import bp as validation_bp

    app.register_blueprint(validation_bp)
    app.register_blueprint(ledger_bp)
    
    from app.api.treasury import bp as treasury_bp

    app.register_blueprint(treasury_bp)

    from app.api.risks import bp as risks_bp

    app.register_blueprint(risks_bp)

    from app.api.recommendations import bp as recommendations_bp
    from app.api.simulations import bp as simulations_bp

    app.register_blueprint(simulations_bp)
    app.register_blueprint(recommendations_bp)
    from app.api.dashboard import bp as dashboard_bp

    app.register_blueprint(dashboard_bp)

    from app.cli import extraction_cli, risks_cli

    app.cli.add_command(extraction_cli)
    app.cli.add_command(risks_cli)

    @app.get("/api/v1/health")
    def health():
        db.session.execute(text("SELECT 1"))
        return jsonify({"status": "ok", "database": "up"})

    return app