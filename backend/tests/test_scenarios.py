"""Scenario names must not simulate a workflow outcome."""

from __future__ import annotations

import time


def _wait(client, run_id: str, timeout: float = 180) -> str:
    deadline = time.time() + timeout
    status = "running"
    while time.time() < deadline:
        status = client.get(f"/api/workflow/{run_id}/status").json()["status"]
        if status in {"completed", "failed", "cancelled"}:
            return status
        time.sleep(0.3)
    return status


def _approve(client, run_id: str, timeout: float = 60) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = client.get(f"/api/workflow/{run_id}/status").json()["status"]
        if status == "awaiting_plan_approval":
            res = client.post(f"/api/workflow/{run_id}/plan/approve")
            assert res.status_code == 200, res.text
            return
        if status in {"completed", "failed", "cancelled"}:
            raise AssertionError(f"run finished as {status} before approval")
        time.sleep(0.25)
    raise AssertionError("approval timeout")


def _start(client, label: str, max_iterations: int = 3) -> str:
    proj = client.post(
        "/api/projects",
        json={
            "name": f"Scenario {label}",
            "user_request": "Build a REST API for managing student records with tests.",
            "max_iterations": max_iterations,
        },
    )
    assert proj.status_code == 200
    run = client.post(
        "/api/workflow/run",
        json={
            "project_id": proj.json()["id"],
            "user_request": "Build a REST API for managing student records with tests.",
            "demo_scenario": label,
            "max_iterations": max_iterations,
        },
    )
    assert run.status_code == 200, run.text
    body = run.json()
    assert body["demo_scenario"] == ""
    assert body["demo_mode"] is False
    _approve(client, body["id"])
    return body["id"]


def test_successful_run_uses_executed_tests(client):
    rid = _start(client, "successful_run")
    assert _wait(client, rid) == "completed"
    names = [e["event"] for e in client.get(f"/api/workflow/{rid}/events").json()]
    assert "planner_completed" in names or "planner.completed" in names
    assert "coder_completed" in names or "coder.completed" in names
    assert "test_completed" in names or "test.completed" in names
    evals = client.get(f"/api/evaluation/{rid}").json()
    assert evals[-1]["status"] == "PASS"
    tester = [o for o in client.get(f"/api/workflow/{rid}/outputs").json()["outputs"] if o["agent"] == "tester"]
    assert tester[-1]["output"]["executed"] is True
    assert tester[-1]["output"]["status"] == "PASS"
    run = client.get(f"/api/workflow/{rid}").json()
    assert run["final_output"]["success"] is True
    files = client.get(f"/api/projects/{run['project_id']}/files").json()["files"]
    assert any(str(f["path"]).endswith("api.py") for f in files)
    client.post(f"/api/workflow/{rid}/preview/stop")


def test_a_failure_label_does_not_force_failing_tests(client):
    rid = _start(client, "test_failure")
    assert _wait(client, rid) == "completed"
    events = client.get(f"/api/workflow/{rid}/events").json()
    tests = [e for e in events if e["event"] in {"test_completed", "test.completed"}]
    assert tests
    assert tests[0]["payload"]["status"] == "PASS"
    assert tests[0]["payload"]["executed"] is True
    client.post(f"/api/workflow/{rid}/preview/stop")


def test_max_iterations_stops_a_real_test_failure(client, monkeypatch):
    def fail_tests(context):
        del context
        return {
            "status": "FAIL",
            "executed": True,
            "reached_execution": True,
            "tests_run": 1,
            "tests_passed": 0,
            "tests_failed": 1,
            "errors": ["assert False"],
            "failure_class": "assertion",
            "log": "assertion failed",
        }

    monkeypatch.setattr("app.graph.nodes.tester_agent.run", fail_tests)
    rid = _start(client, "test_failure", max_iterations=1)
    status = _wait(client, rid)
    assert status == "failed"
    evals = client.get(f"/api/evaluation/{rid}").json()
    assert evals
    assert evals[-1]["status"] == "FAIL"
    events = [e["event"] for e in client.get(f"/api/workflow/{rid}/events").json()]
    assert "reexecution_started" not in events
    assert "reexecution.started" not in events
    client.post(f"/api/workflow/{rid}/preview/stop")
