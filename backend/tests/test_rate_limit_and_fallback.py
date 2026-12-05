"""Regression tests for rate limits, quota exhaustion, Retry-After, and same-provider fallback rejection."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from app.agents.llm import (
    LLMCallError,
    RoutedLLMProvider,
    bind_provider_attempt_scope,
    classify_llm_exception,
    extract_retry_after,
    reset_provider_attempt_scope,
    resolve_stage_route,
    retry_delay_seconds,
)
from app.agents.planner import PlannerAgent


class _MockGenAIClientError(Exception):
    def __init__(self, message: str, code: int = 429, details: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


class _MockResponse:
    def __init__(self, headers: dict[str, str] | None = None) -> None:
        self.headers = headers or {}


class _MockHTTPStatusError(Exception):
    def __init__(self, message: str, status_code: int = 429, headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response = _MockResponse(headers)


def test_gemini_resource_exhausted_classified_as_quota():
    err_msg = (
        "429 RESOURCE_EXHAUSTED. {'error': {'code': 429, "
        "'message': 'You exceeded your current quota, please check your plan and billing details. "
        "* Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 20, "
        "model: gemini-3-flash, description: Generate content requests per day limit exceeded on Free Tier. "
        "Please retry in 14h2m57.237417789s.', 'status': 'RESOURCE_EXHAUSTED'}}"
    )
    exc = _MockGenAIClientError(
        err_msg,
        code=429,
        details={
            "error": {
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.RetryInfo",
                        "retryDelay": "50577s",
                    }
                ]
            }
        },
    )

    delay = extract_retry_after(exc)
    assert delay is not None
    assert delay > 50000

    classified = classify_llm_exception(exc)
    assert classified is not None
    assert classified.kind == "quota"
    assert classified.retryable is False
    assert classified.usage.get("transient") is False
    assert "Gemini free-tier daily request quota was reached" in str(classified)


def test_temporary_rate_limit_classified_and_delay_extracted():
    exc = _MockHTTPStatusError(
        "429 Too Many Requests: Rate limit exceeded. Try again in 5 seconds.",
        status_code=429,
        headers={"retry-after": "5"},
    )
    delay = extract_retry_after(exc)
    assert delay == 5.0

    classified = classify_llm_exception(exc)
    assert classified is not None
    assert classified.kind == "rate_limit"
    assert classified.retryable is True
    assert classified.usage.get("transient") is True
    assert classified.usage.get("retry_after") == 5.0

    # Ensure retry_delay_seconds respects the retry_after with jitter
    calc_delay = retry_delay_seconds(classified, attempt=1)
    assert 5.0 <= calc_delay <= 6.0


def test_same_provider_fallback_rejection():
    cfg = SimpleNamespace(
        llm_provider="gemini",
        model_name="gemini-3-flash-preview",
        planner_llm_provider="gemini",
        planner_model_name="gemini-3-flash-preview",
        fallback_llm_provider="gemini",
        fallback_model_name="gemini-3-flash-preview",
        llm_allow_provider_fallback=True,
        provider_key_present=lambda p: True,
    )
    route = resolve_stage_route("planner", cfg)
    assert route["primary_provider"] == "gemini"
    assert route["fallback_provider"] == "gemini"
    assert route["fallback_authorized"] is True
    # Crucial: fallback_configured must be False when primary and fallback are the same provider
    assert route["fallback_configured"] is False


def test_distinct_fallback_provider_allowed():
    cfg = SimpleNamespace(
        llm_provider="gemini",
        model_name="gemini-3-flash-preview",
        planner_llm_provider="gemini",
        planner_model_name="gemini-3-flash-preview",
        fallback_llm_provider="openrouter",
        fallback_model_name="openrouter/free",
        llm_allow_provider_fallback=True,
        provider_key_present=lambda p: True,
    )
    route = resolve_stage_route("planner", cfg)
    assert route["primary_provider"] == "gemini"
    assert route["fallback_provider"] == "openrouter"
    assert route["fallback_authorized"] is True
    assert route["fallback_configured"] is True


def test_planner_fails_fast_on_gemini_quota_exhaustion(monkeypatch):
    err_msg = (
        "429 RESOURCE_EXHAUSTED. You exceeded your current quota. "
        "Generate content requests per day limit exceeded on Free Tier. Please retry in 14h."
    )
    quota_exc = _MockGenAIClientError(err_msg, code=429)

    class _MockPlannerLLM:
        name = "gemini"
        model_name = "gemini-3-flash-preview"
        calls = 0

        def complete(self, *args, **kwargs):
            self.calls += 1
            raise classify_llm_exception(quota_exc)

    mock_llm = _MockPlannerLLM()
    monkeypatch.setattr("app.agents.planner.get_llm", lambda *a: mock_llm)
    monkeypatch.setattr("app.agents.planner.time.sleep", lambda s: None)

    with pytest.raises(LLMCallError) as caught:
        PlannerAgent().run({
            "user_request": "Build a test app",
            "project_id": "test-quota-fast",
            "session_id": "s1",
            "run_id": "r1",
        })

    assert caught.value.kind == "quota"
    assert caught.value.retryable is False
    # Verified: Planner did NOT retry; attempts used: 1 of 2
    assert "Planner attempts used: 1 of 2" in str(caught.value)
    assert mock_llm.calls == 1


def test_routed_provider_switches_to_fallback_on_primary_quota(monkeypatch):
    token = bind_provider_attempt_scope()
    try:
        class _MockPrimary:
            name = "gemini"
            def complete(self, *args, **kwargs):
                raise classify_llm_exception(_MockGenAIClientError("429 RESOURCE_EXHAUSTED. daily quota exceeded", code=429))

        class _MockFallback:
            name = "openrouter"
            def complete(self, *args, **kwargs):
                return json.dumps({"project_objective": "Build app", "requirements_summary": []}), {"provider": "openrouter"}

        cfg = SimpleNamespace(
            llm_provider="gemini",
            model_name="gemini-3-flash-preview",
            planner_llm_provider="gemini",
            planner_model_name="gemini-3-flash-preview",
            fallback_llm_provider="openrouter",
            fallback_model_name="openrouter/free",
            llm_allow_provider_fallback=True,
            provider_key_present=lambda p: True,
            llm_max_concurrent_requests=2,
            llm_request_timeout=10,
        )

        def mock_instantiate(provider_name, *args, **kwargs):
            if provider_name == "gemini":
                return _MockPrimary()
            return _MockFallback()

        monkeypatch.setattr("app.agents.llm._instantiate_concrete_provider", mock_instantiate)

        router = RoutedLLMProvider(stage="planner", settings=cfg)
        text, usage = router.complete("system", "user")
        assert "project_objective" in text
        assert usage["fallback_used"] is True
        assert usage["provider"] == "openrouter"
    finally:
        reset_provider_attempt_scope(token)
