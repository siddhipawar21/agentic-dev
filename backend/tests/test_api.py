def test_health_starts_without_api_key(client):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["demo_mode"] is True
    assert body["llm_configured"] is False
    assert body["memory_storage_mode"] == "local"
    assert body["sqlite_connected"] is True
    assert "not configured" in body["llm_message"].lower() or "DEMO" in body["llm_message"]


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
