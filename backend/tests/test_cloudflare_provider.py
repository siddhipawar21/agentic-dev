"""Unit and integration tests for Cloudflare Workers AI LLM provider adapter, routing, and fallback."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.agents.llm import (
    CloudflareLLMProvider,
    LLMCallError,
    RoutedLLMProvider,
    bind_provider_attempt_scope,
    classify_llm_exception,
    fetch_cloudflare_available_models,
    normalize_model_for_provider,
    reset_provider_attempt_scope,
    resolve_stage_route,
)
from app.config import get_settings
from app.utils.security import redact_sensitive


def test_cloudflare_model_normalization():
    cfg = SimpleNamespace(
        cloudflare_default_model="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        model_name="gemini-3-flash-preview",
    )
    # Default when None or empty
    assert normalize_model_for_provider("cloudflare", None, cfg) == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    assert normalize_model_for_provider("cloudflare", "", cfg) == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"

    # Deprecated model name mapped to active catalog identifier
    assert (
        normalize_model_for_provider("cloudflare", "@cf/meta/llama-3.1-8b-instruct", cfg)
        == "@cf/meta/llama-3.1-8b-instruct-fp8"
    )
    assert (
        normalize_model_for_provider("cloudflare", "@cf/meta/llama-3.1-8b-instruct-fp8", cfg)
        == "@cf/meta/llama-3.1-8b-instruct-fp8"
    )
    assert (
        normalize_model_for_provider("cloudflare", "@cf/deepseek-ai/deepseek-r1-distill-qwen-32b", cfg)
        == "@cf/deepseek-ai/deepseek-r1-distill-qwen-32b"
    )

    # Shorthand model names normalized to canonical @cf/ identifier
    assert (
        normalize_model_for_provider("cloudflare", "llama-3.3-70b", cfg)
        == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    )
    assert (
        normalize_model_for_provider("cloudflare", "llama-3.1-8b", cfg)
        == "@cf/meta/llama-3.1-8b-instruct-fp8"
    )
    assert (
        normalize_model_for_provider("cloudflare", "mistral-7b", cfg)
        == "@cf/mistral/mistral-7b-instruct-v0.1"
    )

    # Cross-provider slug normalized to default Cloudflare model
    assert (
        normalize_model_for_provider("cloudflare", "gemini-3-flash-preview", cfg)
        == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    )
    assert (
        normalize_model_for_provider("cloudflare", "openrouter/free", cfg)
        == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    )
    assert (
        normalize_model_for_provider("cloudflare", "gpt-4o", cfg)
        == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    )


def test_cloudflare_missing_credentials_fails_fast():
    # Missing token and account ID
    cfg = SimpleNamespace(cloudflare_account_id="", cloudflare_api_token="", model_name="@cf/meta/llama-3.3-70b-instruct-fp8-fast")
    provider = CloudflareLLMProvider(settings=cfg)
    with pytest.raises(LLMCallError) as caught:
        provider.complete("system", "user")
    assert caught.value.kind == "authentication"
    assert caught.value.retryable is False
    assert "CLOUDFLARE_API_TOKEN" in str(caught.value)

    # Missing account ID only
    cfg2 = SimpleNamespace(cloudflare_account_id="", cloudflare_api_token="cf-token-123", model_name="@cf/meta/llama-3.3-70b-instruct-fp8-fast")
    provider2 = CloudflareLLMProvider(settings=cfg2)
    with pytest.raises(LLMCallError) as caught2:
        provider2.complete("system", "user")
    assert caught2.value.kind == "authentication"
    assert caught2.value.retryable is False


def test_cloudflare_model_availability_check_succeeds_when_in_catalog(monkeypatch):
    cfg = SimpleNamespace(
        cloudflare_account_id="cf-acc-123",
        cloudflare_api_token="cf-token-abc",
        cloudflare_default_model="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        model_name="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        llm_request_timeout=10,
    )
    provider = CloudflareLLMProvider(settings=cfg)

    # Mock fetch_cloudflare_available_models
    monkeypatch.setattr(
        "app.agents.llm.fetch_cloudflare_available_models",
        lambda account_id, api_token: [
            "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
            "@cf/meta/llama-3.1-8b-instruct",
        ],
    )

    # Mock ChatOpenAI invoke
    mock_msg = MagicMock()
    mock_msg.content = json.dumps({"project_objective": "Cloudflare Workers AI app"})
    mock_msg.response_metadata = {
        "finish_reason": "stop",
        "token_usage": {"prompt_tokens": 12, "completion_tokens": 24},
    }
    mock_msg.usage_metadata = {"input_tokens": 12, "output_tokens": 24}

    with patch("langchain_openai.ChatOpenAI.invoke", return_value=mock_msg):
        text, usage = provider.complete(
            "You are a planner. Return JSON.",
            "test",
            model_name="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        )
        assert "Cloudflare Workers AI app" in text
        assert usage["provider"] == "cloudflare"
        assert usage["model"] == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"


def test_cloudflare_model_availability_check_rejects_unavailable_model(monkeypatch):
    cfg = SimpleNamespace(
        cloudflare_account_id="cf-acc-123",
        cloudflare_api_token="cf-token-abc",
        cloudflare_default_model="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        model_name="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
    )
    provider = CloudflareLLMProvider(settings=cfg)

    # Catalog does not contain the requested model
    monkeypatch.setattr(
        "app.agents.llm.fetch_cloudflare_available_models",
        lambda account_id, api_token: ["@cf/meta/llama-3.1-8b-instruct"],
    )

    with pytest.raises(LLMCallError) as caught:
        provider.complete("system", "user", model_name="@cf/meta/unknown-model")

    assert caught.value.kind == "invalid_model"
    assert caught.value.retryable is False
    assert "@cf/meta/unknown-model" in str(caught.value)


def test_cloudflare_stage_routing_and_fallback():
    cfg = SimpleNamespace(
        llm_provider="gemini",
        model_name="gemini-3-flash-preview",
        planner_llm_provider="cloudflare",
        planner_model_name="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        fallback_llm_provider="cloudflare",
        fallback_model_name="@cf/meta/llama-3.1-8b-instruct",
        llm_allow_provider_fallback=True,
        provider_key_present=lambda p: p in {"gemini", "cloudflare"},
    )
    # Stage-specific planner route
    planner_route = resolve_stage_route("planner", cfg)
    assert planner_route["primary_provider"] == "cloudflare"
    assert planner_route["primary_model"] == "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    assert planner_route["primary_configured"] is True

    # Coder stage route with Cloudflare as authorized fallback
    coder_route = resolve_stage_route("coder", cfg)
    assert coder_route["primary_provider"] == "gemini"
    assert coder_route["fallback_provider"] == "cloudflare"
    assert coder_route["fallback_model"] == "@cf/meta/llama-3.1-8b-instruct-fp8"
    assert coder_route["fallback_authorized"] is True
    assert coder_route["fallback_configured"] is True


def test_cloudflare_error_classification():
    # 1. Authentication failure (HTTP 401 / 403)
    auth_exc = Exception("Error code: 401 - {'success': False, 'errors': [{'code': 10000, 'message': 'Authentication error'}]}")
    setattr(auth_exc, "status_code", 401)
    classified = classify_llm_exception(auth_exc)
    assert classified is not None
    assert classified.kind == "authentication"
    assert classified.retryable is False

    # 2. Invalid model (HTTP 404)
    model_exc = Exception("Error code: 404 - {'success': False, 'errors': [{'code': 7000, 'message': 'Model not found'}]}")
    setattr(model_exc, "status_code", 404)
    classified = classify_llm_exception(model_exc)
    assert classified is not None
    assert classified.kind == "invalid_model"
    assert classified.retryable is False

    # 3. Invalid request parameters (HTTP 400)
    param_exc = Exception("Error code: 400 - {'success': False, 'errors': [{'code': 1000, 'message': 'unsupported parameter response_format'}]}")
    setattr(param_exc, "status_code", 400)
    classified = classify_llm_exception(param_exc)
    assert classified is not None
    assert classified.kind == "invalid_request"
    assert classified.retryable is False

    # 4. Transient rate limit (HTTP 429 with retry-after)
    rate_exc = Exception("Error code: 429 - Rate limit reached. Please try again in 5s.")
    setattr(rate_exc, "status_code", 429)
    classified = classify_llm_exception(rate_exc)
    assert classified is not None
    assert classified.kind == "rate_limit"
    assert classified.retryable is True
    assert classified.usage.get("retry_after") == 5.0

    # 5. Quota exhausted
    quota_exc = Exception("Error code: 429 - Cloudflare Workers AI daily quota limit exceeded")
    setattr(quota_exc, "status_code", 429)
    classified = classify_llm_exception(quota_exc)
    assert classified is not None
    assert classified.kind == "quota"
    assert classified.retryable is False
    assert "Cloudflare Workers AI daily quota" in str(classified)


def test_routed_provider_switches_to_cloudflare_on_primary_quota(monkeypatch):
    token = bind_provider_attempt_scope()
    try:
        class _MockGemini:
            name = "gemini"
            def complete(self, *args, **kwargs):
                raise classify_llm_exception(Exception("429 RESOURCE_EXHAUSTED. Generate content requests per day limit exceeded"))

        class _MockCloudflare:
            name = "cloudflare"
            def complete(self, *args, **kwargs):
                return json.dumps({"project_objective": "Built with Cloudflare"}), {
                    "provider": "cloudflare",
                    "model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
                }

        cfg = SimpleNamespace(
            llm_provider="gemini",
            model_name="gemini-3-flash-preview",
            fallback_llm_provider="cloudflare",
            fallback_model_name="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
            llm_allow_provider_fallback=True,
            provider_key_present=lambda p: True,
            llm_max_concurrent_requests=2,
            llm_request_timeout=10,
        )

        def mock_instantiate(provider_name, *args, **kwargs):
            if provider_name == "gemini":
                return _MockGemini()
            return _MockCloudflare()

        monkeypatch.setattr("app.agents.llm._instantiate_concrete_provider", mock_instantiate)

        router = RoutedLLMProvider(stage="planner", settings=cfg)
        text, usage = router.complete("system", "user")
        assert "Built with Cloudflare" in text
        assert usage["fallback_used"] is True
        assert usage["provider"] == "cloudflare"
    finally:
        reset_provider_attempt_scope(token)


def test_cloudflare_secret_redaction():
    sample_log = (
        "Configuring client: CLOUDFLARE_API_TOKEN=cf-secret-token-123456789 and "
        "CLOUDFLARE_ACCOUNT_ID=cf-acc-secret-987654321 with Bearer cf-secret-token-123456789"
    )
    redacted = redact_sensitive(sample_log)
    assert "cf-secret-token" not in redacted
    assert "cf-acc-secret" not in redacted
    assert "[REDACTED]" in redacted


def test_cloudflare_malformed_response_handling():
    from app.agents.llm import parse_complete_json_object, IncompleteJSONError
    from app.services.file_validation import validate_file_content

    # Incomplete/malformed JSON must raise or fail validation
    malformed_json = '{"project_objective": "Build app", "files": ["app.py", incomplete'
    with pytest.raises((IncompleteJSONError, Exception)):
        parse_complete_json_object(malformed_json)

    # Generated file validation must reject malformed Python
    malformed_py = "def hello(\n    broken syntax here"
    valid, status, errors = validate_file_content("main.py", malformed_py)
    assert valid is False
    assert status == "syntax_error"


def test_cloudflare_live_connectivity_or_graceful_unconfigured():
    settings = get_settings()
    from app.services.provider_diag import provider_diagnostics

    has_creds = bool(settings.cloudflare_account_id.strip() and settings.cloudflare_api_token.strip())
    if not has_creds:
        # Verify that unconfigured credentials report accurately and safely
        diag = provider_diagnostics(live=False)
        assert diag["available_providers"]["cloudflare"] is False
        assert settings.provider_key_present("cloudflare") is False
    else:
        # Live credentials configured: perform real connectivity verification
        from app.agents.llm import fetch_cloudflare_available_models, CloudflareLLMProvider, LLMCallError
        try:
            available = fetch_cloudflare_available_models(
                settings.cloudflare_account_id,
                settings.cloudflare_api_token,
            )
            assert isinstance(available, list)
            provider = CloudflareLLMProvider(settings=settings)
            text, usage = provider.complete("You are a helpful assistant. Return one short sentence.", "Hi")
            assert len(text.strip()) > 0
            assert usage.get("provider") == "cloudflare"
        except LLMCallError as exc:
            if exc.kind in {"connection", "timeout"}:
                pytest.skip(f"Live network access unavailable or timed out in this environment: {exc}")
            raise

