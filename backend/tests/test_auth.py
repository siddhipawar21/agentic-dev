def test_auth_config_is_public(client):
    res = client.get("/api/auth/config")
    assert res.status_code == 200
    body = res.json()
    assert "google_configured" in body
    assert "missing" in body
    assert body["google_configured"] is False
    assert body["password_auth"] is True
    assert body["demo_credentials"]["email"] == "demo@aegisforge.dev"


def test_me_requires_session(client):
    me = client.get("/api/auth/me")
    assert me.status_code == 401


def test_password_signup_login_and_reject_bad_password(client):
    created = client.post(
        "/api/auth/signup",
        json={"email": "siddhi@example.com", "password": "Workspace9!", "name": "Siddhi"},
    )
    assert created.status_code == 200
    assert created.json()["email"] == "siddhi@example.com"
    duplicate = client.post(
        "/api/auth/signup",
        json={"email": "siddhi@example.com", "password": "Workspace9!", "name": "Siddhi"},
    )
    assert duplicate.status_code == 409
    bad = client.post("/api/auth/login", json={"email": "siddhi@example.com", "password": "wrongpass"})
    assert bad.status_code == 401
    ok = client.post("/api/auth/login", json={"email": "siddhi@example.com", "password": "Workspace9!"})
    assert ok.status_code == 200
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "siddhi@example.com"


def test_demo_credentials_login(client):
    res = client.post("/api/auth/login", json={"email": "demo@aegisforge.dev", "password": "AegisForge!2026"})
    assert res.status_code == 200
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "demo@aegisforge.dev"
