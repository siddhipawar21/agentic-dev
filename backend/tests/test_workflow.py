import time


def _wait(client, run_id: str, timeout: float = 90) -> str:
    deadline = time.time() + timeout
    status = "running"
    while time.time() < deadline:
        st = client.get(f"/api/workflow/{run_id}/status")
        assert st.status_code == 200
        status = st.json()["status"]
        if status in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.4)
    return status


def _approve_when_ready(client, run_id: str, timeout: float = 60) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = client.get(f"/api/workflow/{run_id}/status")
        assert st.status_code == 200
        status = st.json()["status"]
        if status == "awaiting_plan_approval":
            plan = client.get(f"/api/workflow/{run_id}/plan")
            assert plan.status_code == 200
            body = plan.json()["plan"]
            assert body.get("project_goal")
            assert not str(body.get("project_goal")).startswith("{")
            res = client.post(f"/api/workflow/{run_id}/plan/approve")
            assert res.status_code == 200, res.text
            assert res.json()["plan_approved"] is True
            return
        if status in {"completed", "failed", "cancelled"}:
            raise AssertionError(f"run reached {status} without awaiting plan approval")
        time.sleep(0.3)
    raise AssertionError("timed out waiting for plan approval")


def test_workflow_demo_run(client):
    proj = client.post(
        "/api/projects",
        json={
            "name": "Workflow Demo",
            "user_request": "Build a REST-style module for managing student records with tests.",
            "max_iterations": 2,
        },
    )
    assert proj.status_code == 200
    pid = proj.json()["id"]
    run = client.post("/api/workflow/run", json={"project_id": pid})
    assert run.status_code == 200
    rid = run.json()["id"]
    assert run.json()["demo_mode"] is False
    _approve_when_ready(client, rid)
    status = _wait(client, rid, timeout=180)
    assert status in {"completed", "failed"}
    events = client.get(f"/api/workflow/{rid}/events")
    names = [e["event"] for e in events.json()]
    assert "workflow.started" in names or "workflow_started" in names
    assert any("planner" in n for n in names)
    assert "plan.awaiting_approval" in names
    assert "plan.approved" in names
    evals = client.get(f"/api/evaluation/{rid}")
    assert evals.status_code == 200
    assert isinstance(evals.json(), list)
    cancel = client.post(f"/api/workflow/{rid}/cancel")
    assert cancel.status_code == 200
    client.post(f"/api/workflow/{rid}/preview/stop")


def test_plan_reject_does_not_start_coder(client):
    proj = client.post(
        "/api/projects",
        json={"name": "Reject me", "user_request": "Build a student records API with tests."},
    )
    rid = client.post("/api/workflow/run", json={"project_id": proj.json()["id"]}).json()["id"]
    deadline = time.time() + 40
    while time.time() < deadline:
        st = client.get(f"/api/workflow/{rid}/status").json()["status"]
        if st == "awaiting_plan_approval":
            break
        time.sleep(0.2)
    rejected = client.post(f"/api/workflow/{rid}/plan/reject", json={"reason": "Not this stack"})
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "cancelled"
    time.sleep(0.8)
    names = [e["event"] for e in client.get(f"/api/workflow/{rid}/events").json()]
    assert "coder.completed" not in names
    assert "coder_completed" not in names
