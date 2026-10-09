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


def test_google_start_without_credentials_preserves_next(client):
    res = client.get("/api/auth/google/start?next=/command-center", follow_redirects=False)
    assert res.status_code == 302
    location = res.headers["location"]
    assert "google_unconfigured" in location
    assert "next=/command-center" in location


def test_google_callback_rejects_invalid_state(client):
    res = client.get("/api/auth/google/callback?code=abc&state=nope", follow_redirects=False)
    assert res.status_code == 302
    assert "invalid_state" in res.headers["location"]


def test_projects_are_isolated_per_user():
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as first, TestClient(app) as second:
        assert first.post("/api/auth/signup", json={"email": "owner-a@example.com", "password": "Workspace9!", "name": "A"}).status_code == 200
        created = first.post("/api/projects", json={"name": "Alpha", "user_request": "Build a student API with tests"})
        assert created.status_code == 200
        project_id = created.json()["id"]
        assert first.get(f"/api/projects/{project_id}").status_code == 200
        assert second.post("/api/auth/signup", json={"email": "owner-b@example.com", "password": "Workspace9!", "name": "B"}).status_code == 200
        listed = second.get("/api/projects")
        assert listed.status_code == 200
        assert all(row["id"] != project_id for row in listed.json())
        hidden = second.get(f"/api/projects/{project_id}")
        assert hidden.status_code == 404
