"""Planner token-limit and malformed-response handling. No live model calls."""

from __future__ import annotations

import json

import pytest

from app.agents.llm import LLMCallError, parse_complete_json_object
from app.agents.planner import PlannerAgent
from app.graph import phases
from app.graph.orchestrator import _after_planner, _finalize_fail


VALID_PLAN = {
    "project_objective": "Build a small task API.",
    "requirements_summary": ["Create a task", "List tasks"],
    "implementation_steps": ["Add the API module", "Cover it with pytest"],
    "files": ["src/api.py", "tests/test_main.py"],
    "dependencies": ["fastapi", "pytest"],
    "test_strategy": ["Test the happy path and a missing task"],
    "acceptance_criteria": ["Pytest passes", "The health route returns ok"],
    "risks": ["The generated file must stay within the syntax checker"],
}


class _ScriptedPlannerLLM:
    def __init__(self, actions: list[object]) -> None:
        self.actions = actions
        self.calls = 0
        self.budgets: list[int | None] = []
        self.prompts: list[str] = []
        self.name = "openai"

    def complete(self, system: str, user: str, max_output_tokens: int | None = None):
        del user
        self.calls += 1
        self.prompts.append(system)
        self.budgets.append(max_output_tokens)
        action = self.actions[min(self.calls - 1, len(self.actions) - 1)]
        if isinstance(action, Exception):
            raise action
        return action


def _run(monkeypatch, actions: list[object], **context):
    llm = _ScriptedPlannerLLM(actions)
    monkeypatch.setattr("app.agents.planner.get_llm", lambda: llm)
    return llm, PlannerAgent().run(
        {
            "user_request": "Build a task API with tests",
            "project_id": "planner-limits",
            "session_id": "planner-session",
            "requirements": "CRUD tasks",
            **context,
        }
    )


def test_valid_planner_response_uses_configured_budget(monkeypatch):
    llm, plan = _run(monkeypatch, [(json.dumps(VALID_PLAN), {"finish_reason": "stop", "completion_tokens": 180})])
    assert llm.calls == 1
    assert llm.budgets == [4096]
    assert plan["project_goal"] == "Build a small task API."
    assert plan["files"] == ["src/api.py", "tests/test_main.py"]
    assert plan["tasks"]
    assert plan["testing"]
    assert plan["evaluation"]
    assert plan["usage"]["planner_attempts"] == 1
    assert plan.get("parse_error") is None


def test_truncated_json_is_not_repaired_into_a_plan():
    truncated = '{"project_objective": "Build", "nested": {"ok": true}'
    with pytest.raises(ValueError):
        parse_complete_json_object(truncated)


def test_truncated_response_retries_once_then_succeeds(monkeypatch):
    truncated = LLMCallError(
        "truncated",
        "The model hit its completion-token limit before the response was complete.",
        usage={"completion_tokens": 2048, "finish_reason": "length"},
        retryable=True,
    )
    llm, plan = _run(
        monkeypatch,
        [truncated, (json.dumps(VALID_PLAN), {"finish_reason": "stop", "completion_tokens": 160})],
        planner_max_retries=1,
    )
    assert llm.calls == 2
    assert llm.budgets == [4096, 4096]
    assert "shorter" in llm.prompts[1].lower()
    assert plan["project_goal"] == "Build a small task API."
    assert plan["usage"]["planner_attempts"] == 2


def test_repeated_truncation_exhausts_the_retry_limit(monkeypatch):
    truncated = LLMCallError(
        "truncated",
        "The model hit its completion-token limit before the response was complete.",
        usage={"completion_tokens": 2048, "prompt_tokens": 1752, "finish_reason": "length"},
        retryable=True,
    )
    with pytest.raises(LLMCallError) as caught:
        _run(monkeypatch, [truncated, truncated], planner_max_retries=1)
    assert caught.value.kind == "truncated"
    assert caught.value.retryable is False
    assert "2 of 2" in str(caught.value)


def test_invalid_json_is_retried_and_then_fails(monkeypatch):
    bad = ("{not json", {"finish_reason": "stop", "completion_tokens": 12})
    with pytest.raises(LLMCallError) as caught:
        _run(monkeypatch, [bad, bad], planner_max_retries=1)
    assert caught.value.kind == "invalid_json"


def test_empty_response_is_not_a_plan(monkeypatch):
    empty = ("", {"finish_reason": "stop", "completion_tokens": 0})
    with pytest.raises(LLMCallError) as caught:
        _run(monkeypatch, [empty], planner_max_retries=0)
    assert caught.value.kind == "empty"


def test_authentication_error_is_not_retried(monkeypatch):
    llm = _ScriptedPlannerLLM(
        [LLMCallError("authentication", "The model provider rejected the credentials.", retryable=False)]
    )
    monkeypatch.setattr("app.agents.planner.get_llm", lambda: llm)
    with pytest.raises(LLMCallError) as caught:
        PlannerAgent().run({"user_request": "Build a task API", "project_id": "planner-auth", "session_id": "s"})
    assert caught.value.kind == "authentication"
    assert llm.calls == 1


def test_provider_timeout_is_not_retried(monkeypatch):
    llm = _ScriptedPlannerLLM(
        [LLMCallError("timeout", "The model provider timed out.", retryable=False)]
    )
    monkeypatch.setattr("app.agents.planner.get_llm", lambda: llm)
    with pytest.raises(LLMCallError) as caught:
        PlannerAgent().run({"user_request": "Build a task API", "project_id": "planner-timeout", "session_id": "s"})
    assert caught.value.kind == "timeout"
    assert llm.calls == 1


def test_coder_does_not_start_without_a_valid_plan():
    assert _after_planner({"status": "failed", "plan_approved": True, "plan": {}}) == "end"
    assert _after_planner({"status": "failed", "plan_approved": False}) == "end"


def test_failed_planning_cannot_produce_evaluation_pass():
    final = _finalize_fail(
        {
            "status": "failed",
            "last_error": "Planner failed: completion token limit",
            "evaluation_result": {"status": "PASS"},
            "iteration_count": 0,
            "max_iterations": 3,
        }
    )
    assert final["status"] == "failed"
    assert final["phase"] == phases.FAILED
    assert final["final_output"]["success"] is False
    assert final["final_output"]["status"] != "evaluation_passed"


def test_openrouter_planner_uses_one_reasoning_control_and_a_shorter_retry(monkeypatch):
    from app.agents.llm import resolve_openrouter_reasoning

    class _OpenRouterLLM:
        def __init__(self) -> None:
            self.calls = 0
            self.systems: list[str] = []
            self.users: list[str] = []
            self.extras: list[dict | None] = []
            self.budgets: list[int | None] = []
            self.name = "openrouter"

        def complete(self, system: str, user: str, max_output_tokens: int | None = None, *, request_extra_body=None):
            self.calls += 1
            self.systems.append(system)
            self.users.append(user)
            self.extras.append(request_extra_body)
            self.budgets.append(max_output_tokens)
            if self.calls == 1:
                raise LLMCallError(
                    "truncated",
                    "The model hit its completion-token limit before the response was complete.",
                    usage={"completion_tokens": 4096, "finish_reason": "length"},
                    retryable=True,
                )
            return json.dumps(VALID_PLAN), {"finish_reason": "stop", "completion_tokens": 180}

    llm = _OpenRouterLLM()
    monkeypatch.setattr("app.agents.planner.get_llm", lambda: llm)
    plan = PlannerAgent().run(
        {
            "user_request": "Build a task API with tests",
            "project_id": "planner-openrouter",
            "session_id": "planner-session",
            "planner_max_retries": 1,
        }
    )
    assert plan["project_goal"] == "Build a small task API."
    assert llm.budgets == [4096, 4096]
    assert llm.systems[0] != llm.systems[1]
    assert llm.users[0] != llm.users[1]
    assert "entire output budget" in llm.users[1]
    for extra in llm.extras:
        assert extra is not None
        resolved = resolve_openrouter_reasoning(
            mode="effort",
            effort="low",
            max_tokens=256,
            request_extra_body=extra,
        )
        assert resolved == {"effort": "minimal"}
        assert "max_tokens" not in resolved

