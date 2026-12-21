from tests.conftest import auth_header


def test_health(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


def test_register_and_me(client, register):
    data = register()
    assert data["user"]["role"] == "ADMIN"
    assert data["company"]["name"] == "ABC Informatique"

    me = client.get("/api/v1/auth/me", headers=auth_header(data["access_token"]))
    assert me.status_code == 200
    assert me.get_json()["user"]["email"] == "admin@abc.tn"


def test_register_duplicate_email(client, register):
    register()
    response = client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Autre SARL",
            "first_name": "A",
            "last_name": "B",
            "email": "ADMIN@abc.tn",
            "password": "Passw0rdOK",
        },
    )
    assert response.status_code == 409


def test_weak_password_rejected(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Test SARL",
            "first_name": "A",
            "last_name": "B",
            "email": "a@b.tn",
            "password": "faible",
        },
    )
    assert response.status_code == 422


def test_register_cannot_inject_role(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "company_name": "Test SARL",
            "first_name": "A",
            "last_name": "B",
            "email": "a@b.tn",
            "password": "Passw0rdOK",
            "role": "ADMIN",
        },
    )
    assert response.status_code == 422


def test_login_ok_and_wrong_password(client, register):
    register()
    ok = client.post("/api/v1/auth/login", json={"email": "admin@abc.tn", "password": "Passw0rdOK"})
    assert ok.status_code == 200
    bad = client.post("/api/v1/auth/login", json={"email": "admin@abc.tn", "password": "Mauvais123"})
    assert bad.status_code == 401


def test_protected_route_without_token(client):
    assert client.get("/api/v1/auth/me").status_code == 401


def test_refresh_token(client, register):
    data = register()
    response = client.post("/api/v1/auth/refresh", headers=auth_header(data["refresh_token"]))
    assert response.status_code == 200
    assert "access_token" in response.get_json()
    # un access token ne doit pas servir à rafraîchir
    bad = client.post("/api/v1/auth/refresh", headers=auth_header(data["access_token"]))
    assert bad.status_code == 401


def test_role_restrictions(client, register):
    admin = register()
    create = client.post(
        "/api/v1/users",
        headers=auth_header(admin["access_token"]),
        json={
            "email": "dir@abc.tn",
            "first_name": "Leila",
            "last_name": "Trabelsi",
            "role": "DIRECTOR",
            "password": "Passw0rdOK",
        },
    )
    assert create.status_code == 201

    login = client.post("/api/v1/auth/login", json={"email": "dir@abc.tn", "password": "Passw0rdOK"})
    director_token = login.get_json()["access_token"]

    forbidden = client.get("/api/v1/users", headers=auth_header(director_token))
    assert forbidden.status_code == 403

    # le directeur peut consulter l'entreprise mais pas la modifier
    assert client.get("/api/v1/company", headers=auth_header(director_token)).status_code == 200
    patch = client.patch(
        "/api/v1/company", headers=auth_header(director_token), json={"name": "Hack SARL"}
    )
    assert patch.status_code == 403


def test_company_data_isolation(client, register):
    company_a = register(email="admin@a.tn", company="Entreprise A")
    company_b = register(email="admin@b.tn", company="Entreprise B")

    # A ne voit que ses propres utilisateurs
    listing = client.get("/api/v1/users", headers=auth_header(company_a["access_token"]))
    emails = [u["email"] for u in listing.get_json()["items"]]
    assert emails == ["admin@a.tn"]

    # A ne peut ni lire ni modifier un utilisateur de B
    b_user_id = company_b["user"]["id"]
    headers = auth_header(company_a["access_token"])
    assert client.get(f"/api/v1/users/{b_user_id}", headers=headers).status_code == 404
    patch = client.patch(f"/api/v1/users/{b_user_id}", headers=headers, json={"is_active": False})
    assert patch.status_code == 404


def test_admin_cannot_deactivate_self(client, register):
    admin = register()
    response = client.patch(
        f"/api/v1/users/{admin['user']['id']}",
        headers=auth_header(admin["access_token"]),
        json={"is_active": False},
    )
    assert response.status_code == 400


def test_deactivated_user_loses_access_immediately(client, register):
    admin = register()
    headers = auth_header(admin["access_token"])
    created = client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "fin@abc.tn",
            "first_name": "Ali",
            "last_name": "Saidi",
            "role": "FINANCIAL_MANAGER",
            "password": "Passw0rdOK",
        },
    ).get_json()["user"]

    token = client.post(
        "/api/v1/auth/login", json={"email": "fin@abc.tn", "password": "Passw0rdOK"}
    ).get_json()["access_token"]
    assert client.get("/api/v1/auth/me", headers=auth_header(token)).status_code == 200

    client.patch(f"/api/v1/users/{created['id']}", headers=headers, json={"is_active": False})
    assert client.get("/api/v1/auth/me", headers=auth_header(token)).status_code == 401


def test_settings_update_and_threshold_validation(client, register):
    admin = register()
    headers = auth_header(admin["access_token"])

    ok = client.patch(
        "/api/v1/company/settings",
        headers=headers,
        json={
            "low_balance_threshold": 5000,
            "critical_balance_threshold": 1000,
            "forecast_horizon_days": 60,
        },
    )
    assert ok.status_code == 200
    assert ok.get_json()["settings"]["forecast_horizon_days"] == 60

    bad = client.patch(
        "/api/v1/company/settings", headers=headers, json={"critical_balance_threshold": 9000}
    )
    assert bad.status_code == 422

    bad_horizon = client.patch(
        "/api/v1/company/settings", headers=headers, json={"forecast_horizon_days": 45}
    )
    assert bad_horizon.status_code == 422