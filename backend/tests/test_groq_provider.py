"""Unit and integration tests for Groq LLM provider adapter, routing, and fallback."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.agents.llm import (
    GroqLLMProvider,
    LLMCallError,
    RoutedLLMProvider,
    bind_provider_attempt_scope,
    classify_llm_exception,
    fetch_groq_available_models,
    normalize_model_for_provider,
    reset_provider_attempt_scope,
    resolve_stage_route,
)
from app.config import get_settings


def test_groq_model_normalization():
    cfg = SimpleNamespace(groq_default_model="llama-3.3-70b-versatile", model_name="gemini-3-flash-preview")
    # Default when None
    assert normalize_model_for_provider("groq", None, cfg) == "llama-3.3-70b-versatile"
    # Valid Groq model preserved
    assert normalize_model_for_provider("groq", "llama-3.1-8b-instant", cfg) == "llama-3.1-8b-instant"
    assert normalize_model_for_provider("groq", "openai/gpt-oss-120b", cfg) == "openai/gpt-oss-120b"
    assert normalize_model_for_provider("groq", "qwen/qwen3.8-27b", cfg) == "qwen/qwen3.8-27b"
    # Cross-provider slug normalized to default Groq model
    assert normalize_model_for_provider("groq", "gemini-3-flash-preview", cfg) == "llama-3.3-70b-versatile"
    assert normalize_model_for_provider("groq", "openrouter/free", cfg) == "llama-3.3-70b-versatile"
    assert normalize_model_for_provider("groq", "gpt-4o", cfg) == "llama-3.3-70b-versatile"


def test_groq_missing_credentials_fails_fast():
    cfg = SimpleNamespace(groq_api_key="", model_name="llama-3.3-70b-versatile")
    provider = GroqLLMProvider(settings=cfg)
    with pytest.raises(LLMCallError) as caught:
        provider.complete("system", "user")
    assert caught.value.kind == "authentication"
    assert caught.value.retryable is False
    assert "GROQ_API_KEY is not configured" in str(caught.value)


def test_groq_model_availability_check_succeeds_when_in_catalog(monkeypatch):
    cfg = SimpleNamespace(
        groq_api_key="gsk-test-mock-key",
        groq_default_model="llama-3.3-70b-versatile",
        model_name="llama-3.3-70b-versatile",
        llm_request_timeout=10,
    )
    provider = GroqLLMProvider(settings=cfg)

    # Mock fetch_groq_available_models
    monkeypatch.setattr(
        "app.agents.llm.fetch_groq_available_models",
        lambda api_key, base_url: ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
    )

    # Mock ChatOpenAI invoke
    mock_msg = MagicMock()
    mock_msg.content = json.dumps({"project_objective": "Build app"})
    mock_msg.response_metadata = {"finish_reason": "stop", "token_usage": {"prompt_tokens": 10, "completion_tokens": 20}}
    mock_msg.usage_metadata = {"input_tokens": 10, "output_tokens": 20}

    with patch("langchain_openai.ChatOpenAI.invoke", return_value=mock_msg):
        text, usage = provider.complete("You are a planner. Return JSON.", "test", model_name="llama-3.3-70b-versatile")
        assert "project_objective" in text
        assert usage["provider"] == "groq"
        assert usage["model"] == "llama-3.3-70b-versatile"


def test_groq_model_availability_check_rejects_unavailable_model(monkeypatch):
    cfg = SimpleNamespace(
        groq_api_key="gsk-test-mock-key",
        groq_default_model="llama-3.3-70b-versatile",
        model_name="llama-3.3-70b-versatile",
    )
    provider = GroqLLMProvider(settings=cfg)

    # Catalog contains only llama-3.1-8b-instant
    monkeypatch.setattr(
        "app.agents.llm.fetch_groq_available_models",
        lambda api_key, base_url: ["llama-3.1-8b-instant"],
    )

    with pytest.raises(LLMCallError) as caught:
        provider.complete("system", "user", model_name="unavailable-groq-model")

    assert caught.value.kind == "invalid_model"
    assert caught.value.retryable is False
    assert "unavailable-groq-model" in str(caught.value)


def test_groq_stage_routing_and_fallback():
    cfg = SimpleNamespace(
        llm_provider="gemini",
        model_name="gemini-3-flash-preview",
        planner_llm_provider="groq",
        planner_model_name="llama-3.3-70b-versatile",
        fallback_llm_provider="groq",
        fallback_model_name="llama-3.1-8b-instant",
        llm_allow_provider_fallback=True,
        provider_key_present=lambda p: p in {"gemini", "groq"},
    )
    # Stage-specific planner route
    planner_route = resolve_stage_route("planner", cfg)
    assert planner_route["primary_provider"] == "groq"
    assert planner_route["primary_model"] == "llama-3.3-70b-versatile"
    assert planner_route["primary_configured"] is True

    # Default stage route with Groq as fallback
    coder_route = resolve_stage_route("coder", cfg)
    assert coder_route["primary_provider"] == "gemini"
    assert coder_route["fallback_provider"] == "groq"
    assert coder_route["fallback_model"] == "llama-3.1-8b-instant"
    assert coder_route["fallback_authorized"] is True
    assert coder_route["fallback_configured"] is True


def test_groq_rpd_quota_classified_as_quota():
    err_text = "Error code: 429 - {'error': {'message': 'Rate limit reached for model llama-3.3-70b-versatile on requests per day (RPD): Limit 14400, Used 14400. Please try again in 12h.', 'type': 'requests', 'code': 'rate_limit_exceeded'}}"
    exc = Exception(err_text)
    setattr(exc, "status_code", 429)

    classified = classify_llm_exception(exc)
    assert classified is not None
    assert classified.kind == "quota"
    assert classified.retryable is False
    assert "Groq daily request or token quota was reached" in str(classified)


def test_groq_transient_rate_limit_classified_as_retryable():
    err_text = "Error code: 429 - {'error': {'message': 'Rate limit reached for model llama-3.3-70b-versatile on requests per minute (RPM): Limit 30, Used 30. Please try again in 2s.', 'type': 'requests', 'code': 'rate_limit_exceeded'}}"
    exc = Exception(err_text)
    setattr(exc, "status_code", 429)

    classified = classify_llm_exception(exc)
    assert classified is not None
    assert classified.kind == "rate_limit"
    assert classified.retryable is True
    assert classified.usage.get("retry_after") == 2.0


def test_groq_authentication_error_is_permanent():
    err_text = "Error code: 401 - {'error': {'message': 'Invalid API Key', 'type': 'invalid_request_error', 'code': 'invalid_api_key'}}"
    exc = Exception(err_text)
    setattr(exc, "status_code", 401)

    classified = classify_llm_exception(exc)
    assert classified is not None
    assert classified.kind == "authentication"
    assert classified.retryable is False


def test_routed_provider_switches_to_groq_on_gemini_quota(monkeypatch):
    token = bind_provider_attempt_scope()
    try:
        class _MockGemini:
            name = "gemini"
            def complete(self, *args, **kwargs):
                raise classify_llm_exception(Exception("429 RESOURCE_EXHAUSTED. Generate content requests per day limit exceeded"))

        class _MockGroq:
            name = "groq"
            def complete(self, *args, **kwargs):
                return json.dumps({"project_objective": "Built with Groq"}), {"provider": "groq", "model": "llama-3.3-70b-versatile"}

        cfg = SimpleNamespace(
            llm_provider="gemini",
            model_name="gemini-3-flash-preview",
            fallback_llm_provider="groq",
            fallback_model_name="llama-3.3-70b-versatile",
            llm_allow_provider_fallback=True,
            provider_key_present=lambda p: True,
            llm_max_concurrent_requests=2,
            llm_request_timeout=10,
        )

        def mock_instantiate(provider_name, *args, **kwargs):
            if provider_name == "gemini":
                return _MockGemini()
            return _MockGroq()

        monkeypatch.setattr("app.agents.llm._instantiate_concrete_provider", mock_instantiate)

        router = RoutedLLMProvider(stage="planner", settings=cfg)
        text, usage = router.complete("system", "user")
        assert "Built with Groq" in text
        assert usage["fallback_used"] is True
        assert usage["provider"] == "groq"
    finally:
        reset_provider_attempt_scope(token)
