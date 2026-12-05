"""Provider configuration and a generated API preview. No simulated product mode."""

from __future__ import annotations

import sys

from app.config import Settings, listening_backend_port
from app.services.provider_diag import provider_diagnostics
from app.utils.paths import PathTraversalError, safe_workspace_path


def test_product_has_no_simulated_provider():
    import app.agents.llm as llm_module

    assert not hasattr(llm_module, "DemoLLMProvider")
    assert not hasattr(llm_module, "demo_plan")
    assert not hasattr(llm_module, "demo_coder_files")


def test_missing_key_is_reported_without_a_demo_category(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    from app.config import get_settings

    get_settings.cache_clear()
    diagnostics = provider_diagnostics(live=False)
    assert diagnostics["configured"] is False
    assert diagnostics["category"] == "authentication"
    assert "demo" not in diagnostics["category"]
    assert "unit-test-key" not in str(diagnostics)
    get_settings.cache_clear()


def test_unconfigured_provider_is_not_ready():
    settings = Settings(
        app_env="production",
        llm_provider="openrouter",
        openrouter_api_key="",
        session_secret="production-test-secret",
    )
    assert settings.llm_configured is False
    assert not hasattr(settings, "effective_demo_mode")


def test_health_reports_the_process_listen_port(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["uvicorn", "app.main:app", "--port", "18766"])
    assert listening_backend_port(18765) == 18766
    monkeypatch.setattr(sys, "argv", ["uvicorn", "app.main:app"])
    assert listening_backend_port(18765) == 18765


def test_static_proxy_rejects_path_traversal(tmp_path):
    try:
        safe_workspace_path(tmp_path, "../.env")
    except PathTraversalError:
        rejected = True
    else:
        rejected = False
    assert rejected
