"""Provider selection and project isolation. There is no simulated mode."""

from __future__ import annotations

import json
import time

from app.agents.planner import PlannerAgent
from app.config import get_settings

FINANCE = (
    "Build FinTrack, a personal finance manager with income and expense transactions, "
    "budgets, savings goals, reports, SQLite, and an interactive frontend."
)
RESTAURANT = (
    "Build a restaurant management system with menu CRUD, orders, tables, billing, and reports."
)
STUDY = (
    "Build StudySphere, a student productivity workspace for courses, study sessions, and notes."
)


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


def _plan(text: str, project_id: str) -> str:
    plan = PlannerAgent().run({"user_request": text, "project_id": project_id, "session_id": "isolation"})
    return json.dumps(plan).lower()


def test_domains_do_not_share_plans():
    finance = _plan(FINANCE, "iso-finance")
    restaurant = _plan(RESTAURANT, "iso-restaurant")
    study = _plan(STUDY, "iso-study")
    assert "transaction" in finance
    assert "studysphere" not in finance
    assert "student" not in finance
    assert "menu" in restaurant
    assert "transaction" not in restaurant
    assert "studysphere" not in restaurant
    assert "studysphere" in study or "student" in study
    assert "transaction" not in study


def test_scenario_names_do_not_change_planning():
    from app.graph.scenarios import normalize_scenario

    assert normalize_scenario("successful_run") == ""
    assert normalize_scenario("test_failure") == ""


def test_missing_provider_refuses_and_creates_no_run(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(type(settings), "provider_ready", property(lambda self: False))
    created = client.post(
        "/api/projects",
        json={"name": "FinTrack isolation", "description": "Personal finance.", "requirements": FINANCE, "user_request": FINANCE},
    )
    assert created.status_code == 200, created.text
    project_id = created.json()["id"]
    before = client.get(f"/api/projects/{project_id}/runs")
    response = client.post("/api/workflow/run", json={"project_id": project_id, "user_request": FINANCE})
    assert response.status_code == 400
    assert "not simulated" in response.text.lower()
    after = client.get(f"/api/projects/{project_id}/runs")
    assert after.json() == before.json()


def test_demo_request_is_rejected(client):
    created = client.post(
        "/api/projects",
        json={"name": "FinTrack isolation", "description": "Personal finance.", "requirements": FINANCE, "user_request": FINANCE},
    )
    response = client.post(
        "/api/workflow/run",
        json={"project_id": created.json()["id"], "user_request": FINANCE, "execution_mode": "demo"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["demo_mode"] is False
    try:
        status = _wait(client, body["id"], {"awaiting_plan_approval", "failed", "cancelled"})
        assert status == "awaiting_plan_approval"
        plan = client.get(f"/api/workflow/{body['id']}/plan").json()["plan"]
        text = json.dumps(plan).lower()
        assert "transaction" in text
        assert "/students" not in text
    finally:
        client.post(f"/api/workflow/{body['id']}/cancel")


def test_configured_provider_is_openrouter_and_not_simulated(monkeypatch):
    import app.agents.llm as llm_module
    from app.agents.llm import OpenRouterLLMProvider

    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "unit-test-key")
    get_settings.cache_clear()
    assert not hasattr(llm_module, "DemoLLMProvider")
    provider = OpenRouterLLMProvider()
    assert provider.name == "openrouter"
    get_settings.cache_clear()
