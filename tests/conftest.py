import pytest

from app import create_app
from app.extensions import db
from config import TestingConfig


@pytest.fixture()
def app():
    app = create_app(TestingConfig)
    with app.app_context():
        db.create_all()
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def register(client):
    """Crée une entreprise + son admin, renvoie la réponse JSON complète."""

    def _register(email="admin@abc.tn", company="ABC Informatique", tax_id=None):
        payload = {
            "company_name": company,
            "first_name": "Sami",
            "last_name": "Ben Ali",
            "email": email,
            "password": "Passw0rdOK",
        }
        if tax_id:
            payload["tax_id"] = tax_id
        response = client.post("/api/v1/auth/register", json=payload)
        assert response.status_code == 201, response.get_json()
        return response.get_json()

    return _register


def auth_header(token):
    return {"Authorization": f"Bearer {token}"}