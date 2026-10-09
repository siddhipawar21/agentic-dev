def test_auth_config_is_public(client):
    res = client.get("/api/auth/config")
    assert res.status_code == 200
    body = res.json()
    assert "google_configured" in body
    assert "missing" in body
    assert body["google_configured"] is False


def test_me_requires_session(client):
    me = client.get("/api/auth/me")
    assert me.status_code == 401
