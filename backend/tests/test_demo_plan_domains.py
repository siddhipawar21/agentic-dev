"""Submitted requests stay on their own subject. The model double is a test fixture."""

from __future__ import annotations

import json

from app.agents.coder import CoderAgent
from app.agents.planner import PlannerAgent
from app.agents.tester import TesterAgent
from app.services.workspace import workspace_service

RESTAURANT = "Build a restaurant system for menus, orders, tables, and bills. Include pytest."
STUDENT = "Build a REST API for managing student records with tests."


def test_planner_and_coder_follow_the_submitted_project():
    plan = PlannerAgent().run(
        {
            "project_name": "Restaurant Management System",
            "user_request": RESTAURANT,
            "requirements": RESTAURANT,
            "project_id": "restaurant-plan-test",
            "session_id": "restaurant-session",
        }
    )
    blob = json.dumps(plan).lower()
    assert "restaurant" in blob or "menu" in blob
    assert "student" not in blob
    assert plan.get("demo_simulated") is not True
    result = CoderAgent().run(
        {
            "user_request": RESTAURANT,
            "project_id": "restaurant-plan-test",
            "session_id": "restaurant-session",
            "plan": plan,
        }
    )
    on_disk = set(workspace_service.existing_files("restaurant-plan-test"))
    assert "src/app.py" in on_disk
    assert "src/records.py" not in on_disk
    source = workspace_service.read_file("restaurant-plan-test", "src/app.py")
    assert "StudentStore" not in source
    tested = TesterAgent().run({"project_id": "restaurant-plan-test", "session_id": "restaurant-session"})
    assert tested["executed"] is True
    assert tested["status"] == "PASS", tested
    assert result["wrote_files"] is True

    student = PlannerAgent().run(
        {
            "user_request": STUDENT,
            "project_id": "student-plan-test",
            "session_id": "student-session",
        }
    )
    assert "student" in json.dumps(student).lower()
    assert "restaurant" not in json.dumps(student).lower()


def test_restaurant_workflow_pauses_for_the_submitted_plan(client):
    created = client.post(
        "/api/projects",
        json={
            "name": "Restaurant Management System",
            "description": "Dining room operations.",
            "requirements": RESTAURANT,
            "user_request": RESTAURANT,
            "max_iterations": 2,
        },
    )
    assert created.status_code == 200, created.text
    run = client.post(
        "/api/workflow/run",
        json={"project_id": created.json()["id"], "user_request": RESTAURANT, "max_iterations": 2},
    )
    assert run.status_code == 200, run.text
    assert run.json()["demo_mode"] is False
    run_id = run.json()["id"]
    import time

    deadline = time.time() + 40
    status = ""
    while time.time() < deadline:
        status = client.get(f"/api/workflow/{run_id}/status").json()["status"]
        if status in {"awaiting_plan_approval", "failed", "cancelled"}:
            break
        time.sleep(0.2)
    assert status == "awaiting_plan_approval"
    plan = client.get(f"/api/workflow/{run_id}/plan").json()["plan"]
    blob = json.dumps(plan).lower()
    assert "student" not in blob
    assert "menu" in blob or "restaurant" in blob
    client.post(f"/api/workflow/{run_id}/cancel")
