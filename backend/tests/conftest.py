from __future__ import annotations

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session", autouse=True)
def test_env(tmp_path_factory):
    data = tmp_path_factory.mktemp("data")
    os.environ["APP_ENV"] = "test"
    os.environ["DEMO_MODE"] = "true"
    os.environ["OPENAI_API_KEY"] = ""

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


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        yield c
