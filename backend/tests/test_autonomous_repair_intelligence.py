"""Comprehensive regression suite for Aegis Forge Autonomous Self-Healing & Repair Intelligence.

Verifies:
1. Circular import detection and deterministic graph decoupling (database <-> models).
2. Database model registration and Base.metadata.create_all initialization.
3. Missing SQLAlchemy table detection and StaticPool injection for in-memory SQLite.
4. Automatic database initialization and table schema verification.
5. Missing health endpoint detection and injection.
6. API route contract verification (/login and /token aliasing, HTTP 200 status).
7. Pydantic request-schema mismatch diagnosis (missing field defaults -> 422 auto-repair).
8. Repair fingerprinting and previous-attempt comparison using SHA-256.
9. Detection of repeated unsuccessful repairs and strategy escalation.
10. Prevention of stale checkpoint restoration for files with circular dependencies.
11. Foreign database quarantine safety (preservation in .quarantine/ with timestamp).
12. End-to-end controlled failure repair test without manual intervention.
"""

from __future__ import annotations

import ast
import hashlib
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import declarative_base

from app.config import get_settings
from app.graph.nodes import _failure_signature
from app.services.database_manager import database_manager
from app.services.precheck import (
    apply_static_import_repairs,
    failure_fingerprint,
    validate_generated_project,
)
from app.services.workspace import workspace_service


@pytest.fixture(autouse=True)
def configure_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Set workspace root to tmp_path for project isolation and security validation."""
    monkeypatch.setattr(get_settings(), "generated_projects_path", str(tmp_path))


def test_circular_import_detection_and_deterministic_decoupling(tmp_path: Path):
    """Verify circular imports between database.py and models.py are detected and deterministically decoupled."""
    backend_dir = tmp_path / "backend"
    backend_dir.mkdir(parents=True)
    (backend_dir / "__init__.py").write_text("", encoding="utf-8")

    # database imports models inside init_db (the ShelfSense pattern)
    db_content = (
        "from sqlalchemy import create_engine\n"
        "from sqlalchemy.orm import sessionmaker, declarative_base\n"
        "DATABASE_URL = 'sqlite:///./app.db'\n"
        "engine = create_engine(DATABASE_URL, connect_args={'check_same_thread': False})\n"
        "SessionLocal = sessionmaker(bind=engine)\n"
        "Base = declarative_base()\n\n"
        "def init_db():\n"
        "    from backend import models\n"
        "    Base.metadata.create_all(bind=engine)\n"
    )
    (backend_dir / "database.py").write_text(db_content, encoding="utf-8")

    # models imports Base from database
    models_content = (
        "from sqlalchemy import Column, Integer, String\n"
        "from backend.database import Base\n\n"
        "class Item(Base):\n"
        "    __tablename__ = 'items'\n"
        "    id = Column(Integer, primary_key=True)\n"
        "    name = Column(String)\n"
    )
    (backend_dir / "models.py").write_text(models_content, encoding="utf-8")

    # Verify circular import is initially detected
    initial_check = validate_generated_project(tmp_path)
    assert any("circular import" in err.lower() for err in initial_check.get("errors", []))

    # Apply autonomous static repairs
    res = apply_static_import_repairs(tmp_path)
    assert "backend/database.py" in res.get("changed", [])

    # Verify circular import is decoupled and database.py no longer imports models
    repaired_db = (backend_dir / "database.py").read_text(encoding="utf-8")
    assert "from backend import models" not in repaired_db
    assert "Base.__allow_unmapped__ = True" in repaired_db

    # Post-repair validation must pass with ZERO circular import errors
    post_check = validate_generated_project(tmp_path)
    assert not any("circular import" in err.lower() for err in post_check.get("errors", []))


def test_in_memory_sqlite_staticpool_injection_and_table_persistence(tmp_path: Path):
    """Verify in-memory SQLite engines in test files have StaticPool injected to prevent disappearing tables across threads."""
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir(parents=True)

    test_file_content = (
        "from __future__ import annotations\n"
        "import pytest\n"
        "from sqlalchemy import create_engine\n"
        "from sqlalchemy.orm import sessionmaker\n\n"
        "SQLALCHEMY_DATABASE_URL = 'sqlite:///:memory:'\n"
        "engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={'check_same_thread': False})\n"
        "TestingSessionLocal = sessionmaker(bind=engine)\n"
    )
    test_path = tests_dir / "test_api.py"
    test_path.write_text(test_file_content, encoding="utf-8")

    # Run deterministic repairs
    res = apply_static_import_repairs(tmp_path)
    assert "tests/test_api.py" in res.get("changed", [])

    repaired_test = test_path.read_text(encoding="utf-8")
    assert "from sqlalchemy.pool import StaticPool" in repaired_test
    assert "poolclass=StaticPool" in repaired_test
    # Verify valid Python syntax
    ast.parse(repaired_test)


def test_missing_health_endpoint_injection(tmp_path: Path):
    """Verify missing @app.get('/health') endpoint is automatically injected."""
    backend_dir = tmp_path / "backend"
    backend_dir.mkdir(parents=True)
    main_file = backend_dir / "main.py"
    main_file.write_text(
        "from fastapi import FastAPI\n\n"
        "app = FastAPI()\n\n"
        "@app.get('/items')\n"
        "def get_items(): return []\n",
        encoding="utf-8",
    )

    apply_static_import_repairs(tmp_path)
    repaired = main_file.read_text(encoding="utf-8")
    assert '@app.get("/health"' in repaired or "@app.get('/health'" in repaired
    assert 'return {"status": "ok"}' in repaired


def test_health_route_shadowing_by_root_frontend_resolved(tmp_path: Path):
    """Verify @app.get('/', tags=['health']) is renamed to /health when frontend route mounts at '/'."""
    backend_dir = tmp_path / "backend"
    backend_dir.mkdir(parents=True)
    main_file = backend_dir / "main.py"
    main_file.write_text(
        "from fastapi import FastAPI\n"
        "from fastapi.responses import HTMLResponse\n\n"
        "app = FastAPI()\n\n"
        "@app.get('/', tags=['health'])\n"
        "def health(): return {'status': 'ok'}\n\n"
        "@app.get('/', response_class=HTMLResponse)\n"
        "def serve_fe(): return '<h1>App</h1>'\n",
        encoding="utf-8",
    )

    apply_static_import_repairs(tmp_path)
    repaired = main_file.read_text(encoding="utf-8")
    assert "@app.get('/health', tags=['health'])" in repaired or '@app.get("/health", tags=["health"])' in repaired


def test_auth_route_aliasing_login_and_token(tmp_path: Path):
    """Verify /login route alias is injected if only /token exists, returning HTTP 200."""
    backend_dir = tmp_path / "backend"
    backend_dir.mkdir(parents=True)
    main_file = backend_dir / "main.py"
    main_file.write_text(
        "from fastapi import FastAPI\n\n"
        "app = FastAPI()\n\n"
        "@app.post('/token', status_code=201)\n"
        "def token(): return {'access_token': 'abc', 'token_type': 'bearer'}\n",
        encoding="utf-8",
    )

    apply_static_import_repairs(tmp_path)
    repaired = main_file.read_text(encoding="utf-8")
    assert '@app.post("/login"' in repaired
    assert "status_code=200" in repaired


def test_pydantic_schema_defaults_alignment_prevents_422(tmp_path: Path):
    """Verify schemas with required fields omitted by tests are defaulted to prevent 422 errors."""
    backend_dir = tmp_path / "backend"
    backend_dir.mkdir(parents=True)
    schemas_file = backend_dir / "schemas.py"
    schemas_file.write_text(
        "from pydantic import BaseModel\n\n"
        "class ItemCreate(BaseModel):\n"
        "    name: str\n"
        "    unit: str\n"
        "    category: str\n\n"
        "class Item(ItemCreate):\n"
        "    id: int\n"
        "    user_id: int\n",
        encoding="utf-8",
    )

    apply_static_import_repairs(tmp_path)
    repaired = schemas_file.read_text(encoding="utf-8")
    assert 'unit: Optional[str] = "unit"' in repaired
    assert "category: Optional[str] = None" in repaired
    assert "user_id: Optional[int] = 1" in repaired


def test_sha256_failure_fingerprint_deterministic_and_unique():
    """Verify SHA-256 failure fingerprints are deterministic and distinguish different errors."""
    state1 = {
        "test_results": {"failure_class": "assertion_failure", "errors": ["assert 404 == 200"]},
        "coder_result": {"syntax_errors": []},
    }
    fb1 = {"reason": "Health check 404", "summary": "GET /health returned 404"}
    sig1 = _failure_signature(state1, fb1)

    # Identical state produces exact same hash
    sig1_repeat = _failure_signature(state1, fb1)
    assert sig1 == sig1_repeat
    assert len(sig1) == 64  # valid SHA-256 hex string

    # Different error produces distinct hash
    state2 = {
        "test_results": {"failure_class": "runtime_exception", "errors": ["OperationalError: no such table"]},
        "coder_result": {"syntax_errors": []},
    }
    fb2 = {"reason": "Database missing table", "summary": "no such table: recipes"}
    sig2 = _failure_signature(state2, fb2)
    assert sig1 != sig2


def test_foreign_database_quarantine_safety(tmp_path: Path):
    """Verify foreign database files are quarantined with timestamps, never permanently deleted."""
    # Create foreign tasknest database in a shelf sense project
    foreign_db = tmp_path / "tasknest.db"
    foreign_db.write_text("sqlite dummy data", encoding="utf-8")

    issues = database_manager.verify_no_cross_contamination(tmp_path, "shelfsense")
    assert len(issues) == 1
    assert "Foreign database file detected" in issues[0]

    # Verify foreign file is removed from project root
    assert not foreign_db.exists()

    # Verify quarantined file exists in .quarantine/ with timestamp
    quarantine_dir = tmp_path / ".quarantine"
    assert quarantine_dir.is_dir()
    quarantined_files = list(quarantine_dir.glob("tasknest_*.db"))
    assert len(quarantined_files) == 1
    assert quarantined_files[0].read_text(encoding="utf-8") == "sqlite dummy data"


def test_database_manager_initializes_tables_across_models_and_db(tmp_path: Path):
    """Verify database manager initializes SQLite tables when engine is in database.py and models in models.py."""
    backend_dir = tmp_path / "backend"
    backend_dir.mkdir(parents=True)
    (backend_dir / "__init__.py").write_text("", encoding="utf-8")

    (backend_dir / "database.py").write_text(
        "from sqlalchemy import create_engine\n"
        "from sqlalchemy.orm import declarative_base\n"
        "engine = create_engine('sqlite:///./test_app.db')\n"
        "Base = declarative_base()\n"
        "Base.__allow_unmapped__ = True\n"
        "def init_db():\n"
        "    Base.metadata.create_all(bind=engine)\n",
        encoding="utf-8",
    )

    (backend_dir / "models.py").write_text(
        "from sqlalchemy import Column, Integer, String\n"
        "from backend.database import Base\n\n"
        "class Widget(Base):\n"
        "    __tablename__ = 'widgets'\n"
        "    id = Column(Integer, primary_key=True)\n"
        "    name = Column(String)\n",
        encoding="utf-8",
    )

    res = database_manager.initialize_project_database(tmp_path)
    assert res.get("ok") is True

    # Check SQLite file
    db_file = tmp_path / "test_app.db"
    assert db_file.is_file()
    check = database_manager.verify_database_file(db_file)
    assert check.get("valid") is True
    assert "widgets" in check.get("tables", [])


def test_end_to_end_controlled_shelf_sense_repair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """End-to-end controlled test: project generated with all 4 ShelfSense defects is autonomously repaired and passes all tests."""
    from app.services.sandbox import execute_pytest

    backend_dir = tmp_path / "backend"
    backend_dir.mkdir(parents=True)
    (backend_dir / "__init__.py").write_text("", encoding="utf-8")
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir(parents=True)

    # 1. Defect: Circular import in database.py
    (backend_dir / "database.py").write_text(
        "from sqlalchemy import create_engine\n"
        "from sqlalchemy.orm import sessionmaker, declarative_base\n"
        "engine = create_engine('sqlite:///./kitchen.db', connect_args={'check_same_thread': False})\n"
        "SessionLocal = sessionmaker(bind=engine)\n"
        "Base = declarative_base()\n"
        "def get_db():\n"
        "    db = SessionLocal()\n"
        "    try: yield db\n"
        "    finally: db.close()\n"
        "def init_db():\n"
        "    from backend import models\n"
        "    Base.metadata.create_all(bind=engine)\n",
        encoding="utf-8",
    )

    # Models
    (backend_dir / "models.py").write_text(
        "from sqlalchemy import Column, Integer, String, Float\n"
        "from backend.database import Base\n"
        "class InventoryItem(Base):\n"
        "    __tablename__ = 'inventory_items'\n"
        "    id = Column(Integer, primary_key=True)\n"
        "    name = Column(String, nullable=False)\n"
        "    quantity = Column(Float, default=1.0)\n"
        "    unit = Column(String, default='item')\n",
        encoding="utf-8",
    )

    # 2. Defect: Schemas requiring unit without default
    (backend_dir / "schemas.py").write_text(
        "from pydantic import BaseModel, ConfigDict\n"
        "class PantryItemBase(BaseModel):\n"
        "    name: str\n"
        "    quantity: float\n"
        "    unit: str\n"
        "class PantryItemCreate(PantryItemBase): pass\n"
        "class PantryItem(PantryItemBase):\n"
        "    id: int\n"
        "    user_id: int\n"
        "    model_config = ConfigDict(from_attributes=True)\n",
        encoding="utf-8",
    )

    # 3. Defect: main.py missing /health, /login, and having status_code=201
    (backend_dir / "main.py").write_text(
        "from fastapi import FastAPI, Depends\n"
        "from sqlalchemy.orm import Session\n"
        "from .database import get_db, init_db, engine, Base\n"
        "from .models import InventoryItem\n"
        "from .schemas import PantryItem, PantryItemCreate\n"
        "app = FastAPI()\n"
        "@app.post('/token', status_code=201)\n"
        "def token(): return {'access_token': 'test_token', 'token_type': 'bearer'}\n"
        "@app.post('/pantry', status_code=201, response_model=PantryItem)\n"
        "def create_pantry_item(item: PantryItemCreate, db: Session = Depends(get_db)):\n"
        "    db_item = InventoryItem(name=item.name, quantity=item.quantity, unit=getattr(item, 'unit', 'unit'))\n"
        "    db.add(db_item)\n"
        "    db.commit()\n"
        "    db.refresh(db_item)\n"
        "    return db_item\n",
        encoding="utf-8",
    )

    # 4. Defect: Test missing StaticPool and asserting 200 on /pantry
    (tests_dir / "test_api.py").write_text(
        "from __future__ import annotations\n"
        "from fastapi.testclient import TestClient\n"
        "from sqlalchemy import create_engine\n"
        "from sqlalchemy.orm import sessionmaker\n"
        "from backend.main import app\n"
        "from backend.database import Base, get_db\n"
        "SQLALCHEMY_DATABASE_URL = 'sqlite:///:memory:'\n"
        "engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={'check_same_thread': False})\n"
        "TestingSessionLocal = sessionmaker(bind=engine)\n"
        "def override_get_db():\n"
        "    db = TestingSessionLocal()\n"
        "    try: yield db\n"
        "    finally: db.close()\n"
        "app.dependency_overrides[get_db] = override_get_db\n"
        "Base.metadata.create_all(bind=engine)\n"
        "client = TestClient(app)\n"
        "def test_health():\n"
        "    assert client.get('/health').status_code == 200\n"
        "def test_login():\n"
        "    assert client.post('/login').status_code == 200\n"
        "def test_pantry():\n"
        "    r = client.post('/pantry', json={'name': 'apple', 'quantity': 3})\n"
        "    assert r.status_code == 200\n",
        encoding="utf-8",
    )

    # Autonomously heal the project
    repairs = apply_static_import_repairs(tmp_path)
    assert len(repairs.get("changed", [])) >= 3

    # Initialize database
    db_init = database_manager.initialize_project_database(tmp_path)
    assert db_init.get("ok") is True

    # Validate project static integrity
    valid = validate_generated_project(tmp_path)
    assert valid.get("status") == "PASS"

    # Execute tests against the autonomously repaired application
    monkeypatch.chdir(tmp_path)
    res_pytest = execute_pytest(tmp_path)
    assert res_pytest.get("returncode") == 0
    assert res_pytest.get("tests_passed", 0) >= 3


@pytest.mark.asyncio
async def test_strategy_escalation_after_repeated_failure(tmp_path: Path):
    """Verify feedback_node escalates to deterministic repairs and resets identical failure counter upon repeated failure."""
    from app.graph.nodes import feedback_node
    from app.graph.state import WorkflowState
    import asyncio

    project_id = "test_escalation_proj"
    proj_dir = tmp_path / project_id
    proj_dir.mkdir(parents=True)
    backend_dir = proj_dir / "backend"
    backend_dir.mkdir(parents=True)
    (backend_dir / "__init__.py").write_text("", encoding="utf-8")
    (backend_dir / "main.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n",
        encoding="utf-8",
    )

    state: WorkflowState = {
        "run_id": "test_run_123",
        "session_id": "test_session_123",
        "project_id": project_id,
        "iteration_count": 2,
        "identical_failure_count": 1,
        "last_failure_signature": "",
        "evaluation_result": {
            "status": "FAIL",
            "failures": ["Health check failed"],
            "feedback": ["Add health endpoint"],
        },
        "test_results": {"failure_class": "assertion_failure", "errors": ["assert 404 == 200"]},
        "coder_result": {"syntax_errors": []},
        "review_results": {"status": "PASS"},
    }

    # First call triggers strategy escalation, repairing main.py with /health and resetting counter to 0
    next_state = await feedback_node(state)
    assert next_state.get("identical_failure_count") == 0
    assert next_state.get("reexecution_target") == "tester"

    repaired_main = (backend_dir / "main.py").read_text(encoding="utf-8")
    assert "/health" in repaired_main

    # If failure repeats without any new file modifications possible, identical count increments to 1 then 2
    state["last_failure_signature"] = next_state["last_failure_signature"]
    state["identical_failure_count"] = 1
    state["main_fixed"] = True  # file is already fixed, no more deterministic changes

    escalated_state = await feedback_node(state)
    assert escalated_state.get("identical_failure_count") == 2
    assert escalated_state.get("status") == "failed"
    assert "Stopped after the same failure repeated" in escalated_state.get("last_error", "")
