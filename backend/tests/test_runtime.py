from app.agents.coder import CoderAgent
from app.agents.tester import TesterAgent
from app.runtime.detect import detect_app_type
from app.runtime.service import runtime_service
from app.services.workspace import workspace_service


def test_detects_fastapi_layout():
    CoderAgent().run({"user_request": "student api", "project_id": "rt-detect", "session_id": "s", "plan": {}})
    root = workspace_service.project_dir("rt-detect")
    detected = detect_app_type(root)
    assert detected["app_type"] == "fastapi"
    assert "src/api.py" in detected["files"]


def test_tester_runs_api_tests():
    CoderAgent().run({"user_request": "student api", "project_id": "rt-test", "session_id": "s", "plan": {}})
    result = TesterAgent().run({"project_id": "rt-test", "session_id": "s"})
    assert result["executed"] is True
    assert result["status"] == "PASS"
    assert result["tests_run"] >= 4


def test_runtime_starts_and_serves_students(client):
    CoderAgent().run({"user_request": "student api", "project_id": "rt-run", "session_id": "s", "plan": {}})
    # Runtime API requires a project row.
    proj = client.post(
        "/api/projects",
        json={"name": "Runtime", "user_request": "Build student records API with tests."},
    )
    pid = proj.json()["id"]
    import shutil

    src = workspace_service.project_dir("rt-run")
    dest = workspace_service.project_dir(pid)
    for item in src.iterdir():
        target = dest / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)
    started = client.post(f"/api/runtime/{pid}/start")
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["state"] == "RUNNING"
    assert body["demo_simulated"] is False
    assert body["port"]
    probe = client.post(f"/api/runtime/{pid}/probe", json={"method": "GET", "path": "/students"})
    assert probe.status_code == 200
    assert probe.json()["status_code"] == 200
    assert probe.json()["elapsed_ms"] >= 0
    create = client.post(
        f"/api/runtime/{pid}/probe",
        json={"method": "POST", "path": "/students", "json_body": {"student_id": "s1", "name": "Ada", "email": "ada@example.com"}},
    )
    assert create.json()["status_code"] == 201
    proxy = client.get(f"/api/runtime/{pid}/proxy/health")
    assert proxy.status_code == 200
    stopped = client.post(f"/api/runtime/{pid}/stop")
    assert stopped.json()["state"] == "IDLE"


def test_plan_preview_endpoint(client):
    proj = client.post(
        "/api/projects",
        json={"name": "Plan me", "user_request": "Build a student records API with tests."},
    )
    pid = proj.json()["id"]
    res = client.post("/api/workflow/plan", json={"project_id": pid, "user_request": "Build student API", "demo_scenario": "successful_run"})
    assert res.status_code == 200
    body = res.json()
    assert "project_goal" in body["plan"]
    assert not str(body["plan"]["project_goal"]).startswith("{")
    assert body["plan"].get("apis")
    assert body["plan"].get("backend")
    assert body["identity"][0] == "PLAN"
    assert body["demo_mode"] is True


def test_memory_status_is_local(client):
    res = client.get("/api/memory/status")
    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "local"
    assert body["sqlite"]["hosting"] == "local"
    assert body["chromadb"]["hosting"] == "local"
    assert body["cloud"]["enabled"] is False


def test_creation_tools_are_inactive_without_keys(client):
    res = client.get("/api/creation/tools")
    assert res.status_code == 200
    tools = res.json()["tools"]
    assert all(t["configured"] is False for t in tools)
    gen = client.post("/api/creation/generate", json={"tasks": [{"type": "image", "prompt": "hero"}]})
    assert gen.status_code == 200
    assert gen.json()["results"][0]["ok"] is False


def test_demo_student_template(client):
    res = client.post("/api/projects/demo/student-api")
    assert res.status_code == 200
    assert res.json()["name"] == "Student Management API"
