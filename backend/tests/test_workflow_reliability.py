"""Workflow state, cancellation, timeout, and stale-run recovery."""

from __future__ import annotations

import asyncio
import time
import uuid

from app.config import get_settings
from app.graph.nodes import coder_node, persist_run
from app.graph.orchestrator import _after_coder
from app.graph.phases import transition_allowed
from app.models.db import DevSession, WorkflowRun, get_db
from app.services.workflow import _record_finished_run, get_run, recover_interrupted_runs, request_cancel, resume_target


def _project(client) -> str:
    response = client.post(
        "/api/projects",
        json={"name": "Reliability", "user_request": "Build a tested records module for students."},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _insert_run(project_id: str, status: str = "running", phase: str = "CODING") -> tuple[str, str]:
    db = get_db()
    try:
        session = DevSession(id=str(uuid.uuid4()), project_id=project_id, user_request="Build a tested records module")
        run = WorkflowRun(
            id=str(uuid.uuid4()),
            project_id=project_id,
            session_id=session.id,
            status=status,
            phase=phase,
            max_iterations=2,
        )
        db.add(session)
        db.add(run)
        db.commit()
        return run.id, session.id
    finally:
        db.close()


def test_an_interrupted_run_with_a_plan_resumes_at_the_coder():
    assert resume_target("INTERRUPTED", None, plan_approved=True, has_plan=True) == "coder"
    assert resume_target("TIMED_OUT", None, plan_approved=False, has_plan=True) == "coder"
    assert resume_target("FAILED", None, plan_approved=False, has_plan=False) == "planner"
    assert resume_target("TESTING", None, plan_approved=True, has_plan=True) == "tester"


def test_invalid_transitions_are_rejected():
    assert transition_allowed("running", "cancelled")
    assert transition_allowed("failed", "running") is False
    assert transition_allowed("failed", "running", explicit_resume=True)
    assert transition_allowed("timed_out", "running", explicit_resume=True)
    assert transition_allowed("interrupted", "running", explicit_resume=True)
    assert transition_allowed("cancelled", "running", explicit_resume=True) is False
    assert transition_allowed("completed", "running", explicit_resume=True) is False


def test_terminal_status_is_not_overwritten(client):
    project_id = _project(client)
    run_id, _session_id = _insert_run(project_id, status="running", phase="CODING")
    persist_run(run_id, status="cancelled", phase="CANCELLED", error_message="stopped")
    persist_run(run_id, status="running", phase="CODING", current_operation="should not apply")
    run = get_run(run_id)
    assert run is not None
    assert run.status == "cancelled"
    assert run.phase == "CANCELLED"


def test_restart_marks_orphaned_runs_interrupted_without_restarting_them(client):
    from datetime import datetime, timedelta, timezone

    project_id = _project(client)
    run_id, _session_id = _insert_run(project_id, status="running", phase="CODING")
    db = get_db()
    try:
        stored = db.get(WorkflowRun, run_id)
        stale = datetime.now(timezone.utc) - timedelta(minutes=10)
        stored.last_heartbeat_at = stale
        stored.last_progress_at = stale
        stored.updated_at = stale
        stored.started_at = stale
        stored.created_at = stale
        db.commit()
    finally:
        db.close()
    assert recover_interrupted_runs() >= 1
    run = get_run(run_id)
    assert run is not None
    assert run.status == "interrupted"
    assert run.phase == "INTERRUPTED"
    assert "kept" in (run.latest_diagnostic or "").lower() or "restart" in (run.latest_diagnostic or "").lower()
    assert recover_interrupted_runs() == 0
    assert get_run(run_id).status == "interrupted"  # type: ignore[union-attr]


def test_heartbeat_from_a_worker_thread_uses_the_captured_generation(client):
    project_id = _project(client)
    run_id, _session_id = _insert_run(project_id, status="running", phase="CODING")
    persist_run(run_id, current_operation="Waiting for the model provider")
    stored = get_run(run_id)
    assert stored is not None
    generation = int(stored.worker_generation or 0)
    from app.services.execution import touch_run_heartbeat

    touch_run_heartbeat((run_id, generation + 1))
    untouched = get_run(run_id)
    assert untouched is not None
    assert untouched.last_heartbeat_at == stored.last_heartbeat_at
    touch_run_heartbeat((run_id, generation))
    refreshed = get_run(run_id)
    assert refreshed is not None
    assert refreshed.last_heartbeat_at is not None
    assert refreshed.last_heartbeat_at >= stored.last_heartbeat_at
    persist_run(run_id, status="cancelled", phase="CANCELLED", allow_resume=True)


def test_recent_heartbeat_survives_another_process_startup(client):
    project_id = _project(client)
    run_id, _session_id = _insert_run(project_id, status="running", phase="CODING")
    persist_run(run_id, current_operation="Waiting for the model provider")
    assert recover_interrupted_runs() == 0
    run = get_run(run_id)
    assert run is not None
    assert run.status == "running"
    persist_run(run_id, status="cancelled", phase="CANCELLED", allow_resume=True)


def test_cancel_before_coder_does_not_start_the_coder_or_tester(client, monkeypatch):
    project_id = _project(client)
    run_id, session_id = _insert_run(project_id, status="running", phase="PLAN_APPROVED")
    request_cancel(run_id)
    called = {"coder": False}

    def fail_if_called(_state):
        called["coder"] = True
        raise AssertionError("coder should not start after cancellation")

    monkeypatch.setattr("app.graph.nodes.coder_agent.run", fail_if_called)
    state = asyncio.run(
        coder_node(
            {
                "run_id": run_id,
                "project_id": project_id,
                "session_id": session_id,
                "iteration_count": 0,
                "user_request": "Build a tested records module",
                "plan": {"project_objective": "records"},
            }
        )
    )
    assert called["coder"] is False
    assert state["status"] == "cancelled"
    assert _after_coder(state) == "end"
    events = client.get(f"/api/workflow/{run_id}/events").json()
    assert not any(item["event"] in {"tester.started", "tester_started", "test.started"} for item in events)


def test_stage_timeout_becomes_a_terminal_state(client, monkeypatch):
    project_id = _project(client)
    run_id, session_id = _insert_run(project_id)
    settings = get_settings()
    previous = settings.agent_stage_timeout
    settings.agent_stage_timeout = 1

    def too_slow(_state):
        time.sleep(2.5)
        return {"generation_status": "ok", "generated_files": [], "errors": []}

    monkeypatch.setattr("app.graph.nodes.coder_agent.run", too_slow)
    try:
        state = asyncio.run(
            coder_node(
                {
                    "run_id": run_id,
                    "project_id": project_id,
                    "session_id": session_id,
                    "iteration_count": 0,
                    "user_request": "Build a tested records module",
                    "plan": {"project_objective": "records"},
                }
            )
        )
    finally:
        settings.agent_stage_timeout = previous
    assert state["status"] == "timed_out"
    assert state["phase"] == "TIMED_OUT"
    run = get_run(run_id)
    assert run is not None
    assert run.status == "timed_out"
    assert _after_coder(state) == "end"


def test_a_later_coder_failure_is_not_labeled_as_evaluation(client):
    project_id = _project(client)
    run_id, _session_id = _insert_run(project_id, status="running", phase="CODING")
    _record_finished_run(
        run_id,
        status="failed",
        phase="FAILED",
        final={"evaluation": {"status": "FAIL"}, "coder": {"generation_status": "failed"}},
        preview=None,
        iteration=1,
        error="Coder failed: manifest for project failed schema validation: Manifest must be a JSON object with a files list",
        success=False,
    )
    run = get_run(run_id)
    assert run is not None
    assert run.current_operation == "Coder failed"
    assert run.error_message.startswith("Coder failed:")


def test_a_terminal_run_ignores_later_phase_writes(client):
    project_id = _project(client)
    run_id, _session_id = _insert_run(project_id, status="interrupted", phase="INTERRUPTED")
    persist_run(run_id, phase="EVALUATION_FAILED", current_operation="Running evaluation")
    run = get_run(run_id)
    assert run is not None
    assert run.status == "interrupted"
    assert run.phase == "INTERRUPTED"
    assert run.current_operation != "Running evaluation"


def test_stale_watchdog_keeps_the_evaluation_error_and_respects_a_fresh_heartbeat(client):
    from datetime import datetime, timedelta, timezone

    from app.services.workflow import recover_stale_runs

    project_id = _project(client)
    stale_id, _session_id = _insert_run(project_id, status="running", phase="EVALUATING")
    live_id, _session_id = _insert_run(project_id, status="running", phase="CODING")
    db = get_db()
    try:
        old = datetime.now(timezone.utc) - timedelta(hours=20)
        fresh = datetime.now(timezone.utc)
        stale = db.get(WorkflowRun, stale_id)
        stale.started_at = old
        stale.created_at = old
        stale.last_heartbeat_at = old
        stale.last_progress_at = old
        stale.updated_at = old
        stale.error_message = "Tests missing dependency. pytest exited with status 2 (missing_dependency)."
        live = db.get(WorkflowRun, live_id)
        live.started_at = old
        live.created_at = old
        live.last_heartbeat_at = fresh
        live.last_progress_at = fresh
        live.updated_at = fresh
        db.commit()
    finally:
        db.close()
    assert recover_stale_runs() >= 1
    abandoned = get_run(stale_id)
    assert abandoned is not None
    assert abandoned.status == "interrupted"
    assert "missing dependency" in abandoned.error_message
    assert "missing dependency" in (abandoned.latest_diagnostic or "")
    assert "not restarted automatically" in (abandoned.latest_diagnostic or "")
    assert get_run(live_id).status == "running"  # type: ignore[union-attr]


def test_evaluation_timeout_is_terminal(client, monkeypatch):
    project_id = _project(client)
    run_id, session_id = _insert_run(project_id, status="running", phase="EVALUATING")
    settings = get_settings()
    previous = settings.agent_stage_timeout
    settings.agent_stage_timeout = 1

    def too_slow(_context):
        time.sleep(2.5)
        return {"status": "PASS", "failures": [], "feedback": [], "criteria": [], "score": None}

    monkeypatch.setattr("app.graph.nodes.evaluation_harness.run", too_slow)
    try:
        from app.graph.nodes import evaluation_node

        state = asyncio.run(
            evaluation_node(
                {
                    "run_id": run_id,
                    "project_id": project_id,
                    "session_id": session_id,
                    "iteration_count": 1,
                    "max_iterations": 3,
                    "user_request": "Build a tested records module",
                    "plan": {"project_objective": "records"},
                    "generated_files": [],
                    "test_results": {"status": "FAIL", "failure_class": "missing_dependency", "errors": ["ModuleNotFoundError"]},
                    "review_results": {},
                }
            )
        )
    finally:
        settings.agent_stage_timeout = previous
    assert state["status"] == "timed_out"
    run = get_run(run_id)
    assert run is not None
    assert run.status == "timed_out"
    assert "timed out" in (run.error_message or "").lower()


def test_cancel_during_repair_does_not_start_another_coder(client, monkeypatch):
    project_id = _project(client)
    run_id, session_id = _insert_run(project_id, status="running", phase="REEXECUTING")
    request_cancel(run_id)
    called = {"coder": False}

    def fail_if_called(_state):
        called["coder"] = True
        raise AssertionError("coder should not start after cancellation")

    monkeypatch.setattr("app.graph.nodes.coder_agent.run", fail_if_called)
    state = asyncio.run(
        coder_node(
            {
                "run_id": run_id,
                "project_id": project_id,
                "session_id": session_id,
                "iteration_count": 2,
                "max_iterations": 3,
                "user_request": "Build a tested records module",
                "plan": {"project_objective": "records"},
                "reexecution_target": "coder",
            }
        )
    )
    assert called["coder"] is False
    assert state["status"] == "cancelled"


def test_retry_rejects_a_cancelled_run(client):
    project_id = _project(client)
    run_id, _session_id = _insert_run(project_id, status="cancelled", phase="CANCELLED")
    response = client.post(f"/api/workflow/{run_id}/retry", json={"stage": "coder"})
    assert response.status_code == 409
    assert get_run(run_id).status == "cancelled"  # type: ignore[union-attr]


def test_retry_stops_when_the_repair_limit_is_reached(client):
    project_id = _project(client)
    run_id, _session_id = _insert_run(project_id, status="failed", phase="FAILED")
    db = get_db()
    try:
        row = db.get(WorkflowRun, run_id)
        assert row is not None
        row.iteration_count = 2
        row.max_iterations = 2
        row.error_message = "Coder failed: manifest for project was not valid JSON."
        db.commit()
    finally:
        db.close()
    response = client.post(f"/api/workflow/{run_id}/retry", json={"stage": "coder"})
    assert response.status_code == 409, response.text
    assert "repair iteration" in response.text.lower()
    saved = get_run(run_id)
    assert saved is not None
    assert saved.status == "failed"
    assert saved.iteration_count == 2


def test_explicit_resume_is_allowed_for_an_interrupted_run(client, monkeypatch):
    project_id = _project(client)
    run_id, _session_id = _insert_run(project_id, status="interrupted", phase="INTERRUPTED")
    monkeypatch.setattr("app.services.workflow._execute_run", lambda *args, **kwargs: None)

    async def noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.services.workflow._execute_run", noop)
    response = client.post(f"/api/workflow/{run_id}/resume")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "running"
