"""Automated test suite verifying the strict OpenAI Credit Protection Policy.

Ensures that:
1. Direct OpenAI API requests to api.openai.com are strictly blocked.
2. OpenAI is never used as an automatic fallback provider.
3. OpenAI API keys (if any) are never treated as active/present.
4. Open-source models with 'openai/' prefix hosted on authorized providers
   (e.g. Groq) route through the authorized provider's endpoint, not OpenAI.
5. User OpenAI API credits remain completely untouched.
"""

from __future__ import annotations

import pytest
from app.agents.llm import (
    LLMCallError,
    OpenAILLMProvider,
    GroqLLMProvider,
    RoutedLLMProvider,
    resolve_stage_route,
)
from app.config import Settings


def test_direct_openai_provider_complete_is_strictly_blocked():
    """Unmocked OpenAILLMProvider.complete must raise LLMCallError and never hit api.openai.com."""
    cfg = Settings(
        llm_provider="openai",
        openai_api_key="sk-test-credit-safety-token",
        model_name="gpt-4o",
    )
    provider = OpenAILLMProvider(settings=cfg, default_model="gpt-4o")

    with pytest.raises(LLMCallError) as exc_info:
        provider.complete(system="System test", user="User prompt")

    err = exc_info.value
    assert err.kind == "invalid_request"
    assert "Direct OpenAI API requests to api.openai.com are strictly forbidden" in str(err)
    assert err.retryable is False


def test_openai_key_never_treated_as_present_in_config():
    """Even if an OpenAI key is provided in settings, provider_key_present('openai') must return False."""
    cfg = Settings(
        openai_api_key="sk-mock-key-that-must-never-be-used",
        gemini_api_key="valid-gemini-key",
        groq_api_key="valid-groq-key",
    )
    assert cfg.provider_key_present("openai") is False
    assert cfg.provider_key_present("gemini") is True
    assert cfg.provider_key_present("groq") is True


def test_resolve_stage_route_excludes_openai_from_fallback_chain():
    """resolve_stage_route must never include 'openai' in fallback_chain, even if explicitly requested."""
    cfg = Settings(
        llm_provider="gemini",
        model_name="gemini-3.1-flash-lite-preview",
        llm_allow_provider_fallback=True,
        fallback_llm_provider="openai",
        fallback_model_name="gpt-4o",
        tertiary_llm_provider="groq",
        tertiary_model_name="openai/gpt-oss-120b",
        gemini_api_key="gemini-test-key",
        groq_api_key="groq-test-key",
        openai_api_key="openai-forbidden-key",
    )

    route = resolve_stage_route("coder", cfg)
    assert route["primary_provider"] == "gemini"

    # Fallback chain must NOT contain 'openai'
    fallback_providers = [p for p, _ in route["fallback_chain"]]
    assert "openai" not in fallback_providers
    # Groq must be present as valid authorized fallback
    assert "groq" in fallback_providers


def test_fallback_skips_openai_if_present_in_chain():
    """RoutedLLMProvider._call_fallback must skip 'openai' and not attempt invocation."""
    cfg = Settings(
        llm_provider="gemini",
        model_name="gemini-3.1-flash-lite-preview",
        llm_allow_provider_fallback=True,
        fallback_llm_provider="openai",
        tertiary_llm_provider="groq",
        tertiary_model_name="openai/gpt-oss-120b",
        gemini_api_key="gemini-test-key",
        groq_api_key="groq-test-key",
    )

    router = RoutedLLMProvider(stage="coder", settings=cfg)

    # Force a fallback call with openai injected into route
    fake_route = {
        "primary_provider": "gemini",
        "primary_model": "gemini-3.1-flash-lite-preview",
        "fallback_chain": [
            ("openai", "gpt-4o"),
            ("groq", "openai/gpt-oss-120b"),
        ],
    }

    # Mock Groq to succeed so we verify it bypassed OpenAI and executed Groq
    groq_called = False

    def fake_groq_complete(self, system, user, max_output_tokens=None, **kwargs):
        nonlocal groq_called
        groq_called = True
        return "groq response", {"source": "groq", "provider": "groq"}

    import unittest.mock as mock
    with mock.patch.object(GroqLLMProvider, "complete", fake_groq_complete):
        text, usage = router._call_fallback(
            cfg=cfg,
            route=fake_route,
            system="test sys",
            user="test user",
            max_output_tokens=100,
            request_extra_body=None,
            primary_model="gemini-3.1-flash-lite-preview",
            cause=None,
        )

    assert groq_called is True
    assert text == "groq response"


def test_groq_model_with_openai_prefix_uses_groq_endpoint():
    """Models named 'openai/gpt-oss-120b' on Groq must use api.groq.com, NOT api.openai.com."""
    cfg = Settings(
        groq_api_key="gsk-valid-groq-key",
        model_name="openai/gpt-oss-120b",
    )
    provider = GroqLLMProvider(settings=cfg, default_model="openai/gpt-oss-120b")
    assert provider.name == "groq"

    key, base_url = provider._connection(cfg)
    assert key == "gsk-valid-groq-key"
    assert base_url == "https://api.groq.com/openai/v1"
    assert "api.openai.com" not in base_url
