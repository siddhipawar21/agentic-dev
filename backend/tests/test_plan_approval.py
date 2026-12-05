"""Plan approval pause, persistence, retry, cancellation, and stale workers."""

from __future__ import annotations

import time

from app.graph.nodes import persist_run
from app.services.execution import bind_worker_generation, reset_worker_generation
from app.services.workflow import get_run
from app.services.workspace import workspace_service

FINTRACK = {
    "name": "FinTrack - Personal Finance Manager",
    "description": "Personal finance manager for household money.",
    "requirements": (
        "Transaction management. Income and expense tracking. Financial dashboard. "
        "Budget management. Savings goals. Reports and charts. SQLite persistence. "
        "Automated tests. Live Preview."
    ),
    "technology_preferences": "Python, FastAPI, SQLite, pytest",
    "evaluation_criteria": "Transactions, budgets, and savings goals must be covered by pytest.",
    "user_request": (
        "Build FinTrack, a personal finance manager with transactions, income and expenses, "
        "a financial dashboard, budgets, savings goals, reports, SQLite, tests, and live preview."
    ),
    "max_iterations": 4,
}


def _wait(client, run_id: str, wanted: set[str], timeout: float = 30) -> str:
    deadline = time.time() + timeout
    status = ""
    while time.time() < deadline:
        current = client.get(f"/api/workflow/{run_id}/status")
        assert current.status_code == 200, current.text
        status = current.json()["status"]
        if status in wanted:
            return status
        time.sleep(0.1)
    return status


def test_fintrack_run_pauses_with_a_persisted_plan(client):
    created = client.post("/api/projects", json=FINTRACK)
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    older = client.post(
        "/api/projects",
        json={"name": "History Keeper", "user_request": "Keep this project unchanged while FinTrack plans."},
    )
    assert older.status_code == 200, older.text
    first = client.post("/api/workflow/run", json={"project_id": project_id, "user_request": FINTRACK["user_request"], "max_iterations": 4})
    assert first.status_code == 200, first.text
    run_id = first.json()["id"]
    duplicate = client.post("/api/workflow/run", json={"project_id": project_id, "user_request": FINTRACK["user_request"], "max_iterations": 4})
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["id"] == run_id

    status = _wait(client, run_id, {"awaiting_plan_approval", "failed", "cancelled", "timed_out"})
    body = client.get(f"/api/workflow/{run_id}/status").json()
    assert status == "awaiting_plan_approval", body
    assert body["phase"] == "AWAITING_PLAN_APPROVAL"
    assert body["plan_approved"] is False
    assert "approval" in (body.get("current_operation") or "").lower()

    preview = client.get(f"/api/workflow/{run_id}/plan")
    assert preview.status_code == 200, preview.text
    plan = preview.json()["plan"]
    assert preview.json()["run_id"] == run_id
    assert "fintrack" in str(plan["project_goal"]).lower() or "transaction" in str(plan).lower()
    assert any("transaction" in str(item).lower() for item in plan.get("apis") or [])
    assert "student" not in str(plan).lower()

    runs = client.get(f"/api/projects/{project_id}/runs").json()
    assert [item["id"] for item in runs] == [run_id]
    history = client.get(f"/api/projects/{older.json()['id']}/runs").json()
    assert history == []

    events = client.get(f"/api/workflow/{run_id}/events").json()
    assert any(event["event"] == "plan.awaiting_approval" for event in events)
    assert not any(event["agent"] == "coder" for event in events)

    approved = client.post(f"/api/workflow/{run_id}/plan/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["id"] == run_id
    assert approved.json()["plan_approved"] is True
    coder = _wait(client, run_id, {"completed", "failed", "cancelled", "timed_out"})
    finished = client.get(f"/api/workflow/{run_id}").json()
    assert finished["id"] == run_id
    assert finished["plan_approved"] is True
    coder_events = client.get(f"/api/workflow/{run_id}/events").json()
    assert any(event["event"] in {"coder.started", "coder_started"} for event in coder_events)
    assert coder in {"completed", "failed", "timed_out"}
    assert workspace_service.existing_files(project_id)


def test_planner_failure_is_visible_and_retry_pauses_again(client, monkeypatch):
    from app.graph.nodes import planner_agent

    def explode(_context):
        raise RuntimeError("Planner could not build a plan for this request.")

    original_run = planner_agent.run
    monkeypatch.setattr(planner_agent, "run", explode)
    created = client.post(
        "/api/projects",
        json={"name": "Broken Plan", "user_request": "Build a small notes API with tests."},
    )
    run = client.post("/api/workflow/run", json={"project_id": created.json()["id"], "user_request": "Build a small notes API with tests."})
    assert run.status_code == 200, run.text
    run_id = run.json()["id"]
    status = _wait(client, run_id, {"failed", "cancelled", "timed_out", "awaiting_plan_approval"})
    detail = client.get(f"/api/workflow/{run_id}/status").json()
    assert status == "failed", detail
    assert "could not build a plan" in (detail.get("error_message") or "").lower()

    monkeypatch.setattr(planner_agent, "run", original_run)
    retried = client.post(f"/api/workflow/{run_id}/retry", json={"stage": "planner"})
    assert retried.status_code == 200, retried.text
    assert retried.json()["id"] == run_id
    again = _wait(client, run_id, {"awaiting_plan_approval", "failed", "cancelled", "timed_out"})
    assert again == "awaiting_plan_approval", client.get(f"/api/workflow/{run_id}/status").json()
    assert client.get(f"/api/workflow/{run_id}/plan").json()["plan"]["project_goal"]


def test_cancelling_the_planner_does_not_start_the_coder(client, monkeypatch):
    from app.graph.nodes import planner_agent

    def hang(context):
        stop = context.get("should_stop")
        for _ in range(100):
            if callable(stop) and stop():
                raise RuntimeError("planner cancelled")
            time.sleep(0.05)
        raise RuntimeError("planner was not cancelled")

    monkeypatch.setattr(planner_agent, "run", hang)
    created = client.post(
        "/api/projects",
        json={"name": "Cancel Plan", "user_request": "Build a notes API and then cancel planning."},
    )
    run = client.post(
        "/api/workflow/run",
        json={"project_id": created.json()["id"], "user_request": "Build a notes API and then cancel planning."},
    )
    run_id = run.json()["id"]
    time.sleep(0.3)
    cancelled = client.post(f"/api/workflow/{run_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    status = _wait(client, run_id, {"cancelled", "failed", "timed_out", "awaiting_plan_approval"})
    assert status == "cancelled", client.get(f"/api/workflow/{run_id}/status").json()
    events = client.get(f"/api/workflow/{run_id}/events").json()
    assert not any(event["agent"] == "coder" for event in events)


def test_planner_stage_timeout_is_reported(client, monkeypatch):
    from app.config import get_settings
    from app.graph.nodes import planner_agent

    def slow(_context):
        time.sleep(2)
        return {"project_goal": "too late"}

    monkeypatch.setattr(planner_agent, "run", slow)
    settings = get_settings()
    previous_timeout = settings.agent_stage_timeout
    settings.agent_stage_timeout = 1
    created = client.post(
        "/api/projects",
        json={"name": "Slow Plan", "user_request": "Build a notes API that the planner does not finish."},
    )
    run = client.post(
        "/api/workflow/run",
        json={"project_id": created.json()["id"], "user_request": "Build a notes API that the planner does not finish."},
    )
    run_id = run.json()["id"]
    try:
        status = _wait(client, run_id, {"timed_out", "failed", "cancelled", "awaiting_plan_approval"}, timeout=15)
        detail = client.get(f"/api/workflow/{run_id}/status").json()
    finally:
        settings.agent_stage_timeout = previous_timeout
    assert status == "timed_out", detail
    assert "planner" in (detail.get("error_message") or detail.get("latest_diagnostic") or "").lower()


def test_stale_worker_cannot_overwrite_a_newer_attempt(client):
    created = client.post(
        "/api/projects",
        json={"name": "Generation Guard", "user_request": "Preserve the newer workflow state."},
    )
    project_id = created.json()["id"]
    from app.models.db import DevSession, WorkflowRun, get_db
    import uuid

    db = get_db()
    try:
        session = DevSession(id=str(uuid.uuid4()), project_id=project_id, user_request="Preserve the newer workflow state.")
        run = WorkflowRun(
            id=str(uuid.uuid4()),
            project_id=project_id,
            session_id=session.id,
            status="running",
            phase="PLANNING",
            worker_generation=2,
            max_iterations=2,
        )
        db.add(session)
        db.add(run)
        db.commit()
        run_id = run.id
    finally:
        db.close()

    stale = bind_worker_generation(run_id, 1)
    try:
        persist_run(run_id, status="failed", phase="FAILED", error_message="stale planner", plan={"project_goal": "stale"})
    finally:
        reset_worker_generation(stale)
    saved = get_run(run_id)
    assert saved is not None
    assert saved.status == "running"
    assert saved.plan is None

    current = bind_worker_generation(run_id, 2)
    try:
        persist_run(
            run_id,
            status="awaiting_plan_approval",
            phase="AWAITING_PLAN_APPROVAL",
            plan={"project_goal": "current plan"},
            plan_approved=False,
        )
    finally:
        reset_worker_generation(current)
    saved = get_run(run_id)
    assert saved is not None
    assert saved.status == "awaiting_plan_approval"
    assert saved.plan["project_goal"] == "current plan"
