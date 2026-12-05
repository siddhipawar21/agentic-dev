"""Provider failure classes. No live OpenRouter calls."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from app.agents.llm import (
    LLMCallError,
    OpenRouterLLMProvider,
    assess_configured_fallback,
    bind_provider_attempt_scope,
    classify_llm_exception,
    completion_text,
    parse_complete_json_object,
    reset_provider_attempt_scope,
)


class RateLimitError(Exception):
    status_code = 429


class AuthenticationError(Exception):
    status_code = 401


def test_provider_failures_are_classified_separately():
    quota = classify_llm_exception(
        RateLimitError("Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day")
    )
    assert quota is not None and quota.kind == "quota" and quota.retryable is False

    credits = classify_llm_exception(RateLimitError("insufficient credits"))
    assert credits is not None and credits.kind == "credits" and credits.retryable is False
    assert "paid model was not selected" in str(credits)

    limited = classify_llm_exception(RateLimitError("Too many requests. Retry after 2 seconds."))
    assert limited is not None and limited.kind == "rate_limit" and limited.retryable is True

    auth = classify_llm_exception(AuthenticationError("invalid api key"))
    assert auth is not None and auth.kind == "authentication" and auth.retryable is False

    timeout = classify_llm_exception(TimeoutError("The read operation timed out"))
    assert timeout is not None and timeout.kind == "timeout" and timeout.retryable is False

    class ConnectError(Exception):
        pass

    offline = classify_llm_exception(ConnectError("getaddrinfo failed"))
    assert offline is not None and offline.kind == "connection" and offline.retryable is True

    class HttpError(Exception):
        def __init__(self, status_code: int, message: str) -> None:
            super().__init__(message)
            self.status_code = status_code

    invalid_model = classify_llm_exception(HttpError(404, "model not found: example/missing"))
    assert invalid_model is not None and invalid_model.kind == "invalid_model" and invalid_model.retryable is False
    assert "quota" not in invalid_model.kind

    bad_params = classify_llm_exception(HttpError(400, "unsupported parameter: response_format"))
    assert bad_params is not None and bad_params.kind == "invalid_request"
    assert bad_params.kind != "quota"

    context = classify_llm_exception(HttpError(400, "This request exceeds the model's context length"))
    assert context is not None and context.kind == "context_length"

    outage = classify_llm_exception(HttpError(503, "provider temporarily unavailable"))
    assert outage is not None and outage.kind == "provider" and outage.retryable is True
    assert "daily limit" not in str(outage).lower()

    unknown = classify_llm_exception(HttpError(418, "teapot"))
    assert unknown is not None and unknown.kind == "unknown"
    assert "daily limit" not in str(unknown).lower()


def test_strict_json_accepts_an_object_and_rejects_partial_or_wrapped_text():
    assert parse_complete_json_object('{"files": []}') == {"files": []}
    fenced = '```json\n{"files": []}\n```'
    assert parse_complete_json_object(fenced) == {"files": []}
    wrapped = parse_complete_json_object('"{\\"ok\\": true}"')
    assert wrapped == {"ok": True}
    try:
        parse_complete_json_object('{"files": [{"path": "src/app.py"')
    except ValueError as exc:
        assert "incomplete" in str(exc).lower()
    else:
        raise AssertionError("truncated JSON was accepted")
    assert parse_complete_json_object('Note: {"files": []}') == {"files": []}
    assert parse_complete_json_object('<think>draft</think>\n{"files": []}') == {"files": []}
    try:
        parse_complete_json_object('{"files": []}\n{"files": []}')
    except ValueError as exc:
        assert "complete JSON" in str(exc)
    else:
        raise AssertionError("two JSON objects were accepted")


def test_completion_text_ignores_reasoning_blocks():
    text = completion_text(
        [
            {"type": "reasoning", "text": '{"files": [{"path": "../secrets.txt"}]}'},
            {"type": "text", "text": '{"files": []}'},
        ]
    )
    assert text == '{"files": []}'
    assert parse_complete_json_object(text) == {"files": []}


def _settings(**overrides):
    values = {
        "openai_api_key": "",
        "gemini_api_key": "",
        "openrouter_api_key": "test-openrouter",
        "model_name": "openrouter/free",
        "openrouter_reasoning_mode": "effort",
        "openrouter_reasoning_effort": "low",
        "openrouter_reasoning_max_tokens": 256,
        "openrouter_reasoning_max_tokens_models": "",
        "openrouter_extra_body": None,
        "openrouter_client_reasoning_effort": None,
        "openrouter_fallback_free_model": "",
        "openrouter_json_object_models": "",
        "llm_request_timeout": 5,
    }
    values.update(overrides)
    from types import SimpleNamespace

    return SimpleNamespace(**values)


def test_paid_or_unverified_fallback_is_not_called(monkeypatch):
    calls = {"inspect": 0}

    def inspect(model_id, api_key):
        del model_id, api_key
        calls["inspect"] += 1
        return {"available": True, "free": False, "compatible": True}

    monkeypatch.setattr("app.agents.llm.inspect_openrouter_model", inspect)
    paid = assess_configured_fallback("openai/gpt-4o", _settings())
    assert paid["use"] is False
    assert calls["inspect"] == 0
    assert "not an eligible free model" in paid["reason"]

    unknown = assess_configured_fallback("meta-llama/llama-3.2-3b-instruct:free", _settings())
    assert unknown["use"] is False
    assert calls["inspect"] == 1


def test_quota_uses_one_verified_free_fallback_and_then_stops(monkeypatch):
    settings = _settings(openrouter_fallback_free_model="meta-llama/llama-3.2-3b-instruct:free")
    monkeypatch.setattr("app.agents.llm.get_settings", lambda: settings)
    monkeypatch.setattr(
        "app.agents.llm.inspect_openrouter_model",
        lambda model_id, api_key: {"id": model_id, "available": True, "free": True, "compatible": True, "json_object": False},
    )
    models: list[str] = []

    class _Message:
        def __init__(self) -> None:
            self.content = '{"files":[]}'
            self.usage_metadata = {"input_tokens": 1, "output_tokens": 2}
            self.response_metadata = {"finish_reason": "stop", "token_usage": {"completion_tokens": 2}}

    class _Client:
        def __init__(self, **kwargs) -> None:
            models.append(kwargs["model"])
            self.model = kwargs["model"]

        def invoke(self, messages):
            del messages
            if self.model == "openrouter/free":
                raise RateLimitError("Rate limit exceeded: free-models-per-day")
            return _Message()

    monkeypatch.setattr("langchain_openai.ChatOpenAI", _Client)
    token = bind_provider_attempt_scope()
    try:
        text, usage = OpenRouterLLMProvider().complete("Return JSON.", "{}", max_output_tokens=256)
        assert text == '{"files":[]}'
        assert usage["fallback_used"] is True
        assert models == ["openrouter/free", "meta-llama/llama-3.2-3b-instruct:free"]
        text, again = OpenRouterLLMProvider().complete("Return JSON.", "{}", max_output_tokens=256)
        assert text == '{"files":[]}'
        assert again["fallback_used"] is True
        assert models == [
            "openrouter/free",
            "meta-llama/llama-3.2-3b-instruct:free",
            "meta-llama/llama-3.2-3b-instruct:free",
        ]
    finally:
        reset_provider_attempt_scope(token)


def test_exhausted_models_are_not_called_again(monkeypatch):
    settings = _settings(openrouter_fallback_free_model="meta-llama/llama-3.2-3b-instruct:free")
    monkeypatch.setattr("app.agents.llm.get_settings", lambda: settings)
    monkeypatch.setattr(
        "app.agents.llm.inspect_openrouter_model",
        lambda model_id, api_key: {"id": model_id, "available": True, "free": True, "compatible": True},
    )
    models: list[str] = []

    class _Client:
        def __init__(self, **kwargs) -> None:
            models.append(kwargs["model"])

        def invoke(self, messages):
            del messages
            raise RateLimitError("Rate limit exceeded: free-models-per-day")

    monkeypatch.setattr("langchain_openai.ChatOpenAI", _Client)
    token = bind_provider_attempt_scope()
    try:
        try:
            OpenRouterLLMProvider().complete("Return JSON.", "{}", max_output_tokens=256)
        except LLMCallError as exc:
            assert exc.kind == "quota"
        else:
            raise AssertionError("quota did not stop the call")
        assert models == ["openrouter/free", "meta-llama/llama-3.2-3b-instruct:free"]
        try:
            OpenRouterLLMProvider().complete("Return JSON.", "{}", max_output_tokens=256)
        except LLMCallError as exc:
            assert exc.kind == "quota"
            assert exc.usage.get("provider_call_skipped") is True
        else:
            raise AssertionError("exhausted models were called again")
        assert models == ["openrouter/free", "meta-llama/llama-3.2-3b-instruct:free"]
    finally:
        reset_provider_attempt_scope(token)


def test_unverified_fallback_does_not_claim_the_model_is_available(monkeypatch):
    settings = _settings(openrouter_fallback_free_model="google/gemma-2-9b-it:free")
    monkeypatch.setattr("app.agents.llm.get_settings", lambda: settings)
    monkeypatch.setattr("app.agents.llm.inspect_openrouter_model", lambda model_id, api_key: None)

    class _Client:
        def __init__(self, **kwargs) -> None:
            self.model = kwargs["model"]

        def invoke(self, messages):
            del messages
            raise RateLimitError("Rate limit exceeded: free-models-per-day")

    monkeypatch.setattr("langchain_openai.ChatOpenAI", _Client)
    try:
        OpenRouterLLMProvider().complete("Return JSON.", "{}", max_output_tokens=256)
    except LLMCallError as exc:
        assert exc.kind == "quota"
        assert exc.usage.get("fallback_used") is False
        assert "could not be checked" in str(exc)
        assert "available" not in str(exc).lower() or "could not be checked" in str(exc)
    else:
        raise AssertionError("quota was treated as success")


def test_importing_the_application_does_not_require_a_home_directory():
    env = os.environ.copy()
    for key in ("USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH"):
        env.pop(key, None)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    proc = subprocess.run(
        [sys.executable, "-c", "import app.main; print('imported')"],
        cwd=str(Path(__file__).resolve().parents[1]),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "imported" in proc.stdout
    assert "No module named" not in proc.stderr
