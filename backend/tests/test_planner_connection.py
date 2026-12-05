"""Planner connection failures. Provider calls are mocked."""

from __future__ import annotations

import asyncio
import json

import pytest

from app.agents.llm import LLMCallError, classify_llm_exception
from app.agents.planner import PlannerAgent
from app.graph import phases
from app.graph.orchestrator import _after_planner, _finalize_fail


VALID_PLAN = {
    "project_objective": "Build a small task API.",
    "requirements_summary": ["Create a task"],
    "implementation_steps": ["Add the API module"],
    "files": ["src/api.py", "tests/test_main.py"],
    "dependencies": ["fastapi"],
    "test_strategy": ["Test the happy path"],
    "acceptance_criteria": ["Pytest passes"],
    "risks": [],
}


class APIConnectionError(Exception):
    def __init__(self, message: str = "Connection error.") -> None:
        super().__init__(message)


class ConnectError(Exception):
    pass


class APITimeoutError(Exception):
    def __init__(self) -> None:
        super().__init__("Request timed out.")


class AuthenticationError(Exception):
    status_code = 401

    def __init__(self) -> None:
        super().__init__("Incorrect API key provided.")


class RateLimitError(Exception):
    status_code = 429


class _ScriptedPlannerLLM:
    def __init__(self, actions: list[object]) -> None:
        self.actions = actions
        self.calls = 0
        self.name = "openrouter"

    def complete(self, system: str, user: str, max_output_tokens: int | None = None):
        del system, user, max_output_tokens
        self.calls += 1
        action = self.actions[min(self.calls - 1, len(self.actions) - 1)]
        if isinstance(action, Exception):
            raise action
        return action


def _connection_error(detail: str) -> APIConnectionError:
    error = APIConnectionError("Connection error.")
    error.__cause__ = ConnectError(detail)
    return error


def _run(monkeypatch, actions: list[object], **context):
    sleeps: list[float] = []
    monkeypatch.setattr("app.agents.planner.time.sleep", lambda delay: sleeps.append(delay))
    llm = _ScriptedPlannerLLM(actions)
    monkeypatch.setattr("app.agents.planner.get_llm", lambda: llm)
    return llm, sleeps, PlannerAgent().run(
        {
            "user_request": "Build a task API with tests",
            "project_id": "planner-connection",
            "session_id": "planner-session",
            "run_id": "run-connection",
            **context,
        }
    )


def test_connection_error_text_is_classified_from_its_cause():
    dns = _connection_error("[Errno 11001] getaddrinfo failed")
    classified = classify_llm_exception(dns)
    assert classified is not None
    assert classified.kind == "connection"
    assert classified.retryable is True
    assert classified.usage["connection_detail"] == "DNS name resolution failed"
    assert classified.usage["cause_type"] == "ConnectError"
    assert classified.usage["http_status"] is None

    refused = _connection_error("Connection refused [WinError 10061]")
    assert classify_llm_exception(refused).usage["connection_detail"] == "connection refused"
    reset = _connection_error("Connection reset by peer [WinError 10054]")
    assert classify_llm_exception(reset).usage["connection_detail"] == "connection reset"
    tls = _connection_error("certificate verify failed")
    assert classify_llm_exception(tls).usage["connection_detail"] == "TLS certificate verification failed"


def test_successful_provider_request(monkeypatch):
    llm, sleeps, plan = _run(monkeypatch, [(json.dumps(VALID_PLAN), {"finish_reason": "stop"})])
    assert llm.calls == 1
    assert sleeps == []
    assert plan["project_goal"] == "Build a small task API."
    assert plan["files"]


def test_transient_connection_error_retries_then_succeeds(monkeypatch):
    llm, sleeps, plan = _run(
        monkeypatch,
        [_connection_error("[Errno 11001] getaddrinfo failed"), (json.dumps(VALID_PLAN), {"finish_reason": "stop"})],
        planner_max_retries=1,
    )
    assert llm.calls == 2
    assert len(sleeps) == 1
    assert plan["project_goal"] == "Build a small task API."


def test_repeated_connection_errors_exhaust_the_retry_limit(monkeypatch):
    with pytest.raises(LLMCallError) as caught:
        _run(
            monkeypatch,
            [_connection_error("Connection refused [WinError 10061]"), _connection_error("Connection refused [WinError 10061]")],
            planner_max_retries=1,
        )
    assert caught.value.kind == "connection"
    assert caught.value.retryable is False
    assert "2 of 2" in str(caught.value)
    assert "connection refused" in str(caught.value)
    assert caught.value.usage["retry_attempted"] is False
    assert caught.value.usage["transient"] is True


def test_connection_timeout_is_not_retried(monkeypatch):
    llm = _ScriptedPlannerLLM([APITimeoutError()])
    monkeypatch.setattr("app.agents.planner.time.sleep", lambda delay: None)
    monkeypatch.setattr("app.agents.planner.get_llm", lambda: llm)
    with pytest.raises(LLMCallError) as caught:
        PlannerAgent().run({"user_request": "Build a task API", "project_id": "planner-timeout", "session_id": "s", "run_id": "run-timeout"})
    assert caught.value.kind == "timeout"
    assert llm.calls == 1


def test_daily_quota_is_classified_as_permanent_and_is_not_retried(monkeypatch):
    quota = RateLimitError(
        "Error code: 429 - {'error': {'message': 'Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day'}}"
    )
    classified = classify_llm_exception(quota)
    assert classified is not None
    assert classified.kind == "quota"
    assert classified.retryable is False
    assert "daily limit" in str(classified)

    transient = RateLimitError("Too many requests. Retry after 2 seconds.")
    transient_classified = classify_llm_exception(transient)
    assert transient_classified is not None
    assert transient_classified.kind == "rate_limit"
    assert transient_classified.retryable is True

    llm = _ScriptedPlannerLLM([quota, (json.dumps(VALID_PLAN), {"finish_reason": "stop"})])
    monkeypatch.setattr("app.agents.planner.time.sleep", lambda delay: None)
    monkeypatch.setattr("app.agents.planner.get_llm", lambda: llm)
    with pytest.raises(LLMCallError) as caught:
        PlannerAgent().run(
            {
                "user_request": "Build a task API",
                "project_id": "planner-quota",
                "session_id": "s",
                "run_id": "run-quota",
                "planner_max_retries": 2,
            }
        )
    assert caught.value.kind == "quota"
    assert llm.calls == 1
    assert "daily limit" in str(caught.value)


def test_authentication_error_is_not_retried(monkeypatch):
    llm = _ScriptedPlannerLLM([AuthenticationError()])
    monkeypatch.setattr("app.agents.planner.time.sleep", lambda delay: None)
    monkeypatch.setattr("app.agents.planner.get_llm", lambda: llm)
    with pytest.raises(LLMCallError) as caught:
        PlannerAgent().run({"user_request": "Build a task API", "project_id": "planner-auth", "session_id": "s", "run_id": "run-auth"})
    assert caught.value.kind == "authentication"
    assert caught.value.usage["http_status"] == 401
    assert llm.calls == 1


def test_exhausted_connection_retries_fail_the_workflow_and_skip_the_coder(monkeypatch):
    from app.graph.nodes import planner_node

    monkeypatch.setattr("app.agents.planner.time.sleep", lambda delay: None)
    monkeypatch.setattr("app.graph.nodes.persist_run", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.graph.nodes._save_output", lambda *args, **kwargs: None)

    async def emit(state, event, agent="system", payload=None, status=""):
        del state, event, agent, payload, status

    monkeypatch.setattr("app.graph.nodes.emit", emit)
    monkeypatch.setattr(
        "app.agents.planner.get_llm",
        lambda: _ScriptedPlannerLLM([_connection_error("Connection reset by peer [WinError 10054]")]),
    )
    state = asyncio.run(
        planner_node(
            {
                "run_id": "run-exhausted",
                "project_id": "planner-exhausted",
                "session_id": "s",
                "user_request": "Build a task API",
                "planner_max_retries": 0,
            }
        )
    )
    assert state["status"] == "failed"
    assert state["phase"] == phases.FAILED
    assert "plan" not in state
    assert state["last_error"].startswith("Planner failed:")
    assert "connection reset" in state["last_error"]
    assert _after_planner(state) == "end"
    final = _finalize_fail({**state, "iteration_count": 0, "evaluation_result": {"status": "PASS"}})
    assert final["final_output"]["success"] is False
    assert final["final_output"]["status"] != "evaluation_passed"
