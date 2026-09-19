import time


def _wait(client, run_id: str, timeout: float = 90) -> str:
    deadline = time.time() + timeout
    status = "running"
    while time.time() < deadline:
        st = client.get(f"/api/workflow/{run_id}/status")
        assert st.status_code == 200
        status = st.json()["status"]
        if status in {"completed", "failed", "cancelled"}:
            return status
        time.sleep(0.3)
    return status


def _start(client, scenario: str, max_iterations: int = 3):
    proj = client.post(
        "/api/projects",
        json={
            "name": f"Scenario {scenario}",
            "user_request": f"Build student records for demo scenario {scenario} with tests.",
            "max_iterations": max_iterations,
        },
    )
    assert proj.status_code == 200
    run = client.post(
        "/api/workflow/run",
        json={"project_id": proj.json()["id"], "demo_scenario": scenario, "max_iterations": max_iterations},
    )
    assert run.status_code == 200
    body = run.json()
    assert body["demo_scenario"] == scenario
    return body["id"]


def test_successful_run_scenario(client):
    rid = _start(client, "successful_run")
    assert _wait(client, rid) == "completed"
    names = [e["event"] for e in client.get(f"/api/workflow/{rid}/events").json()]
    assert "planner_completed" in names
    assert "coder_completed" in names
    assert "test_completed" in names
    assert "review_completed" in names
    assert "evaluation_completed" in names
    assert "reexecution_started" not in names
    evals = client.get(f"/api/evaluation/{rid}").json()
    assert evals[-1]["status"] == "PASS"
    assert evals[-1]["score"] is None
    tester = [o for o in client.get(f"/api/workflow/{rid}/outputs").json()["outputs"] if o["agent"] == "tester"]
    assert tester[-1]["output"]["executed"] is True
    assert tester[-1]["output"]["status"] == "PASS"
    run = client.get(f"/api/workflow/{rid}").json()
    files = client.get(f"/api/projects/{run['project_id']}/files").json()["files"]
    assert any(f["path"].endswith("records.py") and f["type"] == "file" for f in files)
    art = client.get(f"/api/workflow/{rid}/artifact")
    assert art.status_code == 200
    assert art.content[:2] == b"PK"


def test_test_failure_scenario_reexecutes(client):
    rid = _start(client, "test_failure", max_iterations=3)
    assert _wait(client, rid) == "completed"
    events = client.get(f"/api/workflow/{rid}/events").json()
    names = [e["event"] for e in events]
    assert "feedback_generated" in names
    assert "reexecution_started" in names
    tests = [e for e in events if e["event"] == "test_completed"]
    assert tests[0]["payload"]["status"] == "FAIL"
    assert tests[-1]["payload"]["status"] == "PASS"
    assert tests[0]["payload"]["executed"] is True
    evals = client.get(f"/api/evaluation/{rid}").json()
    assert evals[0]["status"] == "FAIL"
    assert evals[-1]["status"] == "PASS"
    assert len(evals) >= 2
    st = client.get(f"/api/workflow/{rid}/status").json()
    assert st["iteration_count"] >= 2
    assert st["iteration_count"] <= st["max_iterations"]
    review_before_pass = [e for e in events if e["event"] == "review_completed"]
    # First pass skips reviewer because tests failed.
    assert len(review_before_pass) >= 1
    coder = [e for e in events if e["event"] == "coder_completed"]
    assert len(coder) >= 2


def test_reviewer_failure_scenario(client):
    rid = _start(client, "reviewer_failure")
    assert _wait(client, rid) == "completed"
    events = client.get(f"/api/workflow/{rid}/events").json()
    reviews = [e for e in events if e["event"] == "review_completed"]
    assert reviews[0]["payload"]["status"] == "FAIL"
    assert reviews[-1]["payload"]["status"] == "PASS"
    assert any(e["event"] == "feedback_generated" for e in events)
    evals = client.get(f"/api/evaluation/{rid}").json()
    assert evals[0]["status"] == "FAIL"
    assert evals[-1]["status"] == "PASS"


def test_evaluation_failure_scenario(client):
    rid = _start(client, "evaluation_failure")
    assert _wait(client, rid) == "completed"
    evals = client.get(f"/api/evaluation/{rid}").json()
    assert evals[0]["status"] == "FAIL"
    assert evals[-1]["status"] == "PASS"
    events = client.get(f"/api/workflow/{rid}/events").json()
    assert any(e["event"] == "feedback_generated" for e in events)
    tests = [e for e in events if e["event"] == "test_completed"]
    assert all(t["payload"]["status"] == "PASS" for t in tests)


def test_memory_retrieval_scenario(client):
    rid = _start(client, "memory_retrieval")
    assert _wait(client, rid) == "completed"
    events = client.get(f"/api/workflow/{rid}/events").json()
    mem = [e for e in events if e["event"] == "memory_retrieved" and e["status"] == "COMPLETED"]
    assert mem
    assert (mem[0]["payload"] or {}).get("counts", {}).get("semantic", 0) >= 1
    outputs = client.get(f"/api/workflow/{rid}/outputs").json()["outputs"]
    planner = next(o for o in outputs if o["agent"] == "planner")
    notes = planner["output"].get("technical_notes") or []
    assert any("semantic memory" in str(n).lower() or "studentstore" in str(n).lower() for n in notes)


def test_max_iterations_enforced(client):
    rid = _start(client, "test_failure", max_iterations=1)
    status = _wait(client, rid)
    assert status in {"completed", "failed"}
    evals = client.get(f"/api/evaluation/{rid}").json()
    assert len(evals) == 1
    assert evals[0]["status"] == "FAIL"
    events = client.get(f"/api/workflow/{rid}/events").json()
    assert "reexecution_started" not in [e["event"] for e in events]
    st = client.get(f"/api/workflow/{rid}/status").json()
    assert st["iteration_count"] <= 1
    art = client.get(f"/api/workflow/{rid}/artifact")
    assert art.status_code == 409
