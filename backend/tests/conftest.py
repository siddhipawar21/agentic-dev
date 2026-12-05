from __future__ import annotations

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session", autouse=True)
def test_env(tmp_path_factory):
    data = tmp_path_factory.mktemp("data")
    os.environ["APP_ENV"] = "test"
    os.environ["OPENAI_API_KEY"] = ""
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["OPENROUTER_API_KEY"] = "unit-test-key"
    os.environ["LLM_PROVIDER"] = "openrouter"
    os.environ["MODEL_NAME"] = "openrouter/free"
    os.environ["PLANNER_LLM_PROVIDER"] = ""
    os.environ["PLANNER_MODEL_NAME"] = ""
    os.environ["CODER_LLM_PROVIDER"] = ""
    os.environ["CODER_MODEL_NAME"] = ""
    os.environ["DIAGNOSIS_LLM_PROVIDER"] = ""
    os.environ["DIAGNOSIS_MODEL_NAME"] = ""
    os.environ["REPAIR_LLM_PROVIDER"] = ""
    os.environ["REPAIR_MODEL_NAME"] = ""
    os.environ["REVIEWER_LLM_PROVIDER"] = ""
    os.environ["REVIEWER_MODEL_NAME"] = ""
    os.environ["FALLBACK_LLM_PROVIDER"] = ""
    os.environ["FALLBACK_MODEL_NAME"] = ""
    os.environ["LLM_ALLOW_PROVIDER_FALLBACK"] = "false"

    # Disable Google OAuth credentials during tests.
    os.environ["GOOGLE_CLIENT_ID"] = ""
    os.environ["GOOGLE_CLIENT_SECRET"] = ""
    os.environ["SESSION_SECRET"] = ""
    os.environ["DATABASE_URL"] = f"sqlite:///{data / 'episodic.db'}"
    os.environ["CHROMA_PATH"] = str(data / "chroma")
    os.environ["GENERATED_PROJECTS_PATH"] = str(data / "generated")
    os.environ["CORS_ORIGINS"] = "http://testserver"
    from app.config import get_settings

    get_settings.cache_clear()
    from app.models.db import init_db

    init_db()
    yield
    from app.runtime.service import runtime_service

    runtime_service.stop_all()
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def scripted_llm(monkeypatch):
    """Keep ordinary tests off the network. This double is not a product mode."""
    from tests.scripted_provider import ScriptedTestProvider

    provider = ScriptedTestProvider()

    def _provider():
        return provider

    monkeypatch.setattr("app.agents.llm.get_llm", _provider)
    monkeypatch.setattr("app.agents.planner.get_llm", _provider)
    monkeypatch.setattr("app.agents.coder.get_llm", _provider)
    monkeypatch.setattr("app.agents.reviewer.get_llm", _provider)
    monkeypatch.setattr("app.api.assistant.get_llm", _provider)


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        yield c
