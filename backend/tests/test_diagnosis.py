import uuid

from app.models.db import AgentOutput, DevSession, WorkflowRun, get_db
from app.services.diagnosis import diagnose_run, grounded_assistant_reply


def test_diagnose_missing_run():
    payload = diagnose_run("missing")
    assert payload["available"] is False


def test_grounded_assistant_does_not_invent_success():
    reply = grounded_assistant_reply(
        "What should I do?",
        ["Tester executed=True status=FAIL log_excerpt=POST /students HTTP 422"],
        {
            "failed": True,
            "agent": "tester",
            "stage": "TESTING",
            "actual_error": "POST /students returned HTTP 422",
            "likely_cause": "The request model requires email.",
            "recommended_solutions": ["Make email optional.", "Update the test payload."],
        },
    )
    assert "422" in reply
    assert "PASS" not in reply
    assert "email" in reply.lower()


def test_coder_manifest_failure_is_not_replaced_by_an_earlier_import(client):
    response = client.post("/api/projects", json={"name": "Diagnosis", "user_request": "Build an inventory app."})
    assert response.status_code == 200, response.text
    project_id = response.json()["id"]
    db = get_db()
    try:
        session = DevSession(id=str(uuid.uuid4()), project_id=project_id, user_request="Build an inventory app.")
        run = WorkflowRun(
            id=str(uuid.uuid4()),
            project_id=project_id,
            session_id=session.id,
            status="failed",
            phase="FAILED",
            max_iterations=3,
            error_message=(
                "Coder failed: manifest for project failed schema validation: "
                "Manifest must be a JSON object with a files list completion_tokens=42 finish_reason=stop"
            ),
            current_operation="Evaluation failed",
        )
        db.add(session)
        db.add(run)
        db.add(
            AgentOutput(
                run_id=run.id,
                agent="tester",
                iteration=0,
                output={
                    "status": "FAIL",
                    "returncode": 2,
                    "executed": True,
                    "errors": ["ModuleNotFoundError: No module named 'app' at tests/test_api.py:3"],
                    "log": (
                        "=================================== ERRORS ====================================\n"
                        "E   ModuleNotFoundError: No module named 'app'\n"
                        "tests/test_api.py:3: in <module>\n"
                        "    from app.main import app\n"
                    ),
                },
            )
        )
        db.commit()
        run_id = run.id
    finally:
        db.close()

    payload = diagnose_run(run_id)
    assert payload["agent"] == "coder"
    assert payload["actual_error"].startswith("Coder failed:")
    assert "ModuleNotFoundError" not in payload["actual_error"]
    assert payload["logs"] == ""
    assert "files list" in payload["likely_cause"]
    assert payload["context_note"]
    assert "did not stop this run" in payload["context_note"]
    assert all("Tester" not in item for item in payload["recommended_solutions"])


def test_coder_timeout_diagnosis_reports_timeout_and_preserved_files():
    from app.models.db import Project
    from app.services.workspace import workspace_service

    project_id = str(uuid.uuid4())
    workspace_service.write_file(project_id, "app/models.py", "class Incident:\n    pass\n")
    workspace_service.write_file(project_id, "app/scoring.py", "def score() -> int:\n    return 1\n")

    db = get_db()
    try:
        project = Project(id=project_id, name="TimeoutDiag", requirements="Build a disaster response API.")
        session = DevSession(id=str(uuid.uuid4()), project_id=project_id, user_request="Build a disaster response API.")
        run = WorkflowRun(
            id=str(uuid.uuid4()),
            project_id=project_id,
            session_id=session.id,
            status="timed_out",
            phase="TIMED_OUT",
            max_iterations=3,
            error_message="The coder stage timed out after 240 seconds.",
            current_operation="coder timed out",
        )
        db.add(project)
        db.add(session)
        db.add(run)
        db.commit()
        run_id = run.id
    finally:
        db.close()

    payload = diagnose_run(run_id)
    assert payload["available"] is True
    assert payload["failed"] is True
    assert payload["agent"] == "coder"
    assert payload["status"] == "timed_out"
    assert "deadline" in payload["likely_cause"].lower() or "timed out" in payload["likely_cause"].lower()
    assert "files list" not in payload["likely_cause"].lower()
    assert set(payload["affected_files"]) == {"app/models.py", "app/scoring.py"}
    assert any("preserved" in step.lower() or "remaining" in step.lower() for step in payload["next_steps"])

