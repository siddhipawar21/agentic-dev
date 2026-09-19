import time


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
    assert run.json()["demo_mode"] is True
    deadline = time.time() + 90
    status = "running"
    while time.time() < deadline:
        st = client.get(f"/api/workflow/{rid}/status")
        assert st.status_code == 200
        status = st.json()["status"]
        if status in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.4)
    assert status in {"completed", "failed"}
    events = client.get(f"/api/workflow/{rid}/events")
    names = [e["event"] for e in events.json()]
    assert "workflow_started" in names
    assert any(n.startswith("planner") for n in names)
    evals = client.get(f"/api/evaluation/{rid}")
    assert evals.status_code == 200
    assert isinstance(evals.json(), list)
    cancel = client.post(f"/api/workflow/{rid}/cancel")
    assert cancel.status_code == 200
