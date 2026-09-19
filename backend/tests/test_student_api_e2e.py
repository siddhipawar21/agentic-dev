import time


def _wait_status(client, run_id: str, wanted: set[str], timeout: float = 180) -> str:
    deadline = time.time() + timeout
    status = "running"
    while time.time() < deadline:
        st = client.get(f"/api/workflow/{run_id}/status")
        assert st.status_code == 200
        status = st.json()["status"]
        if status in wanted:
            return status
        time.sleep(0.3)
    return status


def test_student_api_golden_path(client):
    proj = client.post(
        "/api/projects",
        json={
            "name": "Student Management API",
            "user_request": "Build a REST API for managing student records with CRUD operations, validation, and tests.",
            "technology_preferences": "FastAPI, SQLite, Pydantic, pytest",
            "evaluation_criteria": "All tests must pass. All requested endpoints must exist. Generated project must start successfully.",
            "max_iterations": 3,
        },
    )
    assert proj.status_code == 200
    pid = proj.json()["id"]

    run = client.post(
        "/api/workflow/run",
        json={
            "project_id": pid,
            "user_request": "Build a REST API for managing student records with CRUD operations, validation, and tests.",
            "demo_scenario": "successful_run",
        },
    )
    assert run.status_code == 200
    rid = run.json()["id"]
    assert run.json()["plan_approved"] is False

    status = _wait_status(client, rid, {"awaiting_plan_approval", "failed", "cancelled"}, timeout=60)
    assert status == "awaiting_plan_approval"

    plan_res = client.get(f"/api/workflow/{rid}/plan")
    assert plan_res.status_code == 200
    plan = plan_res.json()["plan"]
    assert plan.get("project_goal")
    assert "student" in str(plan.get("project_goal")).lower()
    assert not str(plan["project_goal"]).startswith("{")
    assert plan.get("backend")
    assert plan.get("apis")
    assert plan.get("files")
    assert plan.get("testing")
    assert plan.get("evaluation")
    assert plan_res.json()["plan_approved"] is False

    coder_before = [e for e in client.get(f"/api/workflow/{rid}/events").json() if "coder" in e["event"]]
    assert coder_before == []

    approved = client.post(f"/api/workflow/{rid}/plan/approve")
    assert approved.status_code == 200
    assert approved.json()["plan_approved"] is True

    final = _wait_status(client, rid, {"completed", "failed", "cancelled"}, timeout=180)
    detail = client.get(f"/api/workflow/{rid}").json()
    assert final == "completed", detail
    assert detail["phase"] == "COMPLETED"
    assert detail["final_output"]["success"] is True
    flags = detail["final_output"]["success_flags"]
    assert flags["plan_approved"] is True
    assert flags["files_created"] is True
    assert flags["tests_passed"] is True
    assert flags["review_passed"] is True
    assert flags["evaluation_passed"] is True
    assert flags["preview_healthy"] is True

    files = client.get(f"/api/workflow/{rid}/files").json()["files"]
    paths = {f["path"] if isinstance(f, dict) else f for f in files}
    assert any(str(p).endswith("api.py") for p in paths)

    evals = client.get(f"/api/evaluation/{rid}").json()
    assert evals[-1]["status"] == "PASS"

    preview = client.get(f"/api/workflow/{rid}/preview/status").json()
    assert preview["health"] == "healthy"
    assert preview["state"] == "RUNNING"
    assert preview["port"]

    listed = client.post(f"/api/runtime/{pid}/probe", json={"method": "GET", "path": "/students"})
    assert listed.json()["status_code"] == 200

    created = client.post(
        f"/api/runtime/{pid}/probe",
        json={"method": "POST", "path": "/students", "json_body": {"student_id": "s1", "name": "Siddhi", "email": "siddhi@example.com"}},
    )
    assert created.json()["status_code"] == 201

    got = client.post(f"/api/runtime/{pid}/probe", json={"method": "GET", "path": "/students/s1"})
    assert got.json()["status_code"] == 200
    assert got.json()["response"]["name"] == "Siddhi"

    updated = client.post(
        f"/api/runtime/{pid}/probe",
        json={"method": "PUT", "path": "/students/s1", "json_body": {"name": "Siddhi Pawar"}},
    )
    assert updated.json()["status_code"] == 200
    assert updated.json()["response"]["name"] == "Siddhi Pawar"

    deleted = client.post(f"/api/runtime/{pid}/probe", json={"method": "DELETE", "path": "/students/s1"})
    assert deleted.json()["status_code"] == 204

    missing = client.post(f"/api/runtime/{pid}/probe", json={"method": "GET", "path": "/students/s1"})
    assert missing.json()["status_code"] == 404

    health = client.post(f"/api/runtime/{pid}/probe", json={"method": "GET", "path": "/health"})
    assert health.json()["status_code"] == 200

    reused = client.post(f"/api/workflow/{rid}/preview/start")
    assert reused.status_code == 200
    assert reused.json()["port"] == preview["port"]

    client.post(f"/api/workflow/{rid}/preview/stop")
