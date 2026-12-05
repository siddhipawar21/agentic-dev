def test_health_starts_without_api_key(client):
    for endpoint in ("/health", "/api/health"):
        res = client.get(endpoint)
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "ok"
        assert "demo_mode" not in body
        assert body["llm_configured"] is True
        assert body["provider_ready"] is True
        assert body["llm_provider"] == "openrouter"
        assert body["llm_model"] == "openrouter/free"
        assert body["configured_provider"] == "openrouter"
        assert body["configured_model"] == "openrouter/free"
        assert body["memory_storage_mode"] == "local"
        assert body["sqlite_connected"] is True

    integ = client.get("/api/integrations")
    assert integ.status_code == 200
    llm = integ.json()["llm"]
    assert llm["provider"] == "openrouter"
    assert llm["model"] == "openrouter/free"
    assert llm["configured"] is True


def test_invalid_project_rejected(client):
    res = client.post("/api/projects", json={"name": "", "user_request": "x"})
    assert res.status_code == 422


def test_project_crud_and_empty_files(client):
    res = client.post(
        "/api/projects",
        json={
            "name": "Student API",
            "description": "Manage student records",
            "requirements": "CRUD students",
            "user_request": "Build a REST-style module for managing student records with tests.",
            "max_iterations": 2,
        },
    )
    assert res.status_code == 200
    pid = res.json()["id"]
    listed = client.get("/api/projects")
    assert listed.status_code == 200
    assert any(p["id"] == pid for p in listed.json())
    one = client.get(f"/api/projects/{pid}")
    assert one.status_code == 200
    files = client.get(f"/api/projects/{pid}/files")
    assert files.status_code == 200
    assert files.json()["files"] == []
    empty_dl = client.get(f"/api/projects/{pid}/download")
    assert empty_dl.status_code == 404
    missing = client.get("/api/projects/does-not-exist")
    assert missing.status_code == 404
