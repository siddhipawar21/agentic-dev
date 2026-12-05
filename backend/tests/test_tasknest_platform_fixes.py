"""Regression test suite for TaskNest platform-level generation, validation, and recovery fixes."""

from __future__ import annotations

import ast
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from app.agents.coder import CoderAgent, run_recovery_pipeline
from app.agents.coder_coordinator import CoderCoordinator, validate_module_contracts
from app.services.file_contracts import (
    discover_missing_local_dependencies,
    ensure_frontend_build_assets,
    required_file_contract,
    synthesize_missing_file,
)
from app.services.file_validation import (
    parse_python_ast_diagnostic,
    repair_python_syntax_deterministically,
    validate_file_content,
)
from app.services.precheck import apply_static_import_repairs, validate_generated_project
from app.services.workspace import workspace_service


def test_1_extra_closing_parenthesis_detected_and_repaired():
    """1. Extra closing parentheses in generated Python files are diagnosed at the exact line and repaired."""
    broken_main = (
        "from fastapi import FastAPI, Depends, HTTPException\n\n"
        "app = FastAPI(title='TaskNest')\n\n"
        "@app.get('/projects/{project_id}')\n"
        "def get_project(project_id: int):\n"
        "    if project_id <= 0:\n"
        "        raise HTTPException(status_code=404, detail='Project not found'))\n"
        "    return {'id': project_id, 'name': 'Alpha'}\n"
    )
    diag = parse_python_ast_diagnostic("backend/app/main.py", broken_main)
    assert diag["ok"] is False
    assert diag["line"] == 8
    assert "unmatched ')'" in diag["message"]

    repaired, fixed, notes = repair_python_syntax_deterministically("backend/app/main.py", broken_main)
    assert fixed is True
    assert notes
    ast.parse(repaired)
    assert "return {'id': project_id, 'name': 'Alpha'}" in repaired


def test_2_missing_closing_parenthesis_detected_and_repaired():
    """2. Missing closing parentheses in generated Python files are diagnosed and repaired."""
    broken_code = (
        "from fastapi import FastAPI\n\n"
        "app = FastAPI(title='TaskNest', version='1.0.0'\n\n"
        "def compute_metrics(tasks: list[dict]:\n"
        "    return {'total': len(tasks)}\n"
    )
    valid_before, _, errs_before = validate_file_content("backend/app/main.py", broken_code)
    assert valid_before is False
    assert errs_before

    repaired, fixed, notes = repair_python_syntax_deterministically("backend/app/main.py", broken_code)
    assert fixed is True
    assert notes
    tree = ast.parse(repaired)
    assert any(isinstance(n, ast.FunctionDef) and n.name == "compute_metrics" for n in tree.body)


def test_3_direct_and_relative_self_imports_detected_and_repaired(tmp_path: Path, monkeypatch):
    """3. Direct and relative self-imports are detected while valid package sibling imports are allowed."""
    monkeypatch.setattr("app.services.precheck.assert_inside_workspace", lambda p: Path(p))
    completed = {
        "backend/app/models.py": "class User:\n    pass\n",
        "backend/app/schemas.py": "class UserRead:\n    pass\n",
    }
    # Valid relative package import of sibling modules must NOT be flagged as self-import
    valid_sibling_import = (
        "from fastapi import FastAPI\n"
        "from . import models, schemas\n"
        "app = FastAPI()\n"
    )
    assert validate_module_contracts("backend/app/main.py", valid_sibling_import, completed) == []

    # Direct self-import must be flagged
    direct_self = "from backend.app.main import app\n"
    direct_issues = validate_module_contracts("backend/app/main.py", direct_self, completed)
    assert any("self-import detected" in i for i in direct_issues)

    # Relative self-import (`from .main import ...` and `from . import main`) must be flagged
    rel_self_1 = "from .main import app\n"
    rel_issues_1 = validate_module_contracts("backend/app/main.py", rel_self_1, completed)
    assert any("relative self-import detected" in i for i in rel_issues_1)

    rel_self_2 = "from . import main, models\n"
    rel_issues_2 = validate_module_contracts("backend/app/main.py", rel_self_2, completed)
    assert any("relative self-import detected" in i for i in rel_issues_2)

    # Verify static import repair removes self-imports and resolves symbols from sibling modules
    pkg = tmp_path / "backend" / "app"
    pkg.mkdir(parents=True)
    (tmp_path / "backend" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "models.py").write_text("class Project:\n    pass\n", encoding="utf-8")
    (pkg / "main.py").write_text(
        "from fastapi import FastAPI\n"
        "from backend.app.main import Project\n"
        "from . import main, models\n"
        "app = FastAPI()\n",
        encoding="utf-8",
    )
    apply_static_import_repairs(tmp_path)
    repaired_main = (pkg / "main.py").read_text(encoding="utf-8")
    assert validate_module_contracts("backend/app/main.py", repaired_main, {"backend/app/models.py": "class Project:\n    pass\n"}) == []


def test_4_circular_imports_two_hop_and_multi_hop_detected_and_repaired(tmp_path: Path, monkeypatch):
    """4. Both 2-hop and multi-hop (A -> B -> C -> A) circular imports are detected and Base cycles are repaired."""
    monkeypatch.setattr("app.services.precheck.assert_inside_workspace", lambda p: Path(p))
    completed = {
        "backend/app/a.py": "from backend.app.b import func_b\ndef func_a():\n    return 1\n",
        "backend/app/b.py": "from backend.app.c import func_c\ndef func_b():\n    return 2\n",
    }
    c_code = "from backend.app.a import func_a\ndef func_c():\n    return func_a()\n"
    issues = validate_module_contracts("backend/app/c.py", c_code, completed)
    assert any("circular import cycle detected" in iss for iss in issues)

    # Database <-> Models circular Base import repair inside backend/app/
    pkg = tmp_path / "backend" / "app"
    pkg.mkdir(parents=True)
    (tmp_path / "backend" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "database.py").write_text(
        "from sqlalchemy import create_engine\n"
        "from backend.app.models import Base\n"
        "engine = create_engine('sqlite:///./test.db')\n",
        encoding="utf-8",
    )
    (pkg / "models.py").write_text(
        "from sqlalchemy import Column, Integer\n"
        "from backend.app.database import Base\n"
        "class Item(Base):\n"
        "    __tablename__ = 'items'\n"
        "    id = Column(Integer, primary_key=True)\n",
        encoding="utf-8",
    )
    apply_static_import_repairs(tmp_path)
    db_repaired = (pkg / "database.py").read_text(encoding="utf-8")
    assert "class Base(" in db_repaired
    assert "from backend.app.models import Base" not in db_repaired


def test_5_missing_required_backend_files_detected_and_synthesized():
    """5. Missing required backend files (e.g. database.py, config.py, main.py) are detected and synthesized."""
    partial_files = {
        "backend/app/models.py": "from .database import Base\nclass User(Base):\n    __tablename__ = 'users'\n",
        "backend/app/schemas.py": "from pydantic import BaseModel\nclass UserRead(BaseModel):\n    id: int\n",
        "backend/app/auth.py": "from .models import User\n",
        "frontend/src/App.tsx": "export default function App() { return <div />; }\n",
    }
    missing_deps = discover_missing_local_dependencies(partial_files)
    assert "backend/app/database.py" in missing_deps

    contract = required_file_contract(
        {"project_objective": "TaskNest AI Project Management"},
        "Build TaskNest full-stack SaaS with FastAPI and React",
        list(partial_files.keys()),
    )
    contract_paths = {item["path"] for item in contract if item["required"]}
    assert "backend/app/database.py" in contract_paths
    assert "backend/app/config.py" in contract_paths
    assert "backend/app/main.py" in contract_paths
    assert "tests/test_api.py" in contract_paths

    for req_path in ("backend/app/database.py", "backend/app/config.py", "backend/app/main.py", "tests/test_api.py"):
        synth = synthesize_missing_file(req_path, partial_files)
        assert synth.strip()
        ast.parse(synth)


def test_6_missing_required_frontend_files_detected_and_synthesized(tmp_path: Path):
    """6. Missing required frontend files (package.json, index.html, AuthContext.tsx) are detected and synthesized."""
    partial_fe = {
        "backend/app/main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
        "frontend/src/components/Dashboard.tsx": (
            "import React from 'react';\n"
            "import { useAuth } from '../context/AuthContext';\n"
            "export const Dashboard: React.FC = () => { const { token } = useAuth(); return <div>{token}</div>; };\n"
        ),
        "frontend/src/App.tsx": (
            "import React from 'react';\n"
            "import { AuthProvider } from './context/AuthContext';\n"
            "import { Dashboard } from './components/Dashboard';\n"
            "export const App: React.FC = () => <AuthProvider><Dashboard /></AuthProvider>;\n"
        ),
    }
    missing_deps = discover_missing_local_dependencies(partial_fe)
    assert "frontend/src/context/AuthContext.tsx" in missing_deps

    auth_ctx_code = synthesize_missing_file("frontend/src/context/AuthContext.tsx", partial_fe)
    assert "AuthProvider" in auth_ctx_code
    assert "useAuth" in auth_ctx_code
    assert validate_file_content("frontend/src/context/AuthContext.tsx", auth_ctx_code)[0] is True

    fe_dir = tmp_path / "frontend" / "src"
    fe_dir.mkdir(parents=True)
    for rel, content in partial_fe.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    (tmp_path / "frontend" / "src" / "context").mkdir(parents=True, exist_ok=True)
    (tmp_path / "frontend" / "src" / "context" / "AuthContext.tsx").write_text(auth_ctx_code, encoding="utf-8")

    created_assets = ensure_frontend_build_assets(tmp_path)
    assert "frontend/package.json" in created_assets
    assert "frontend/index.html" in created_assets
    assert "static/index.html" in created_assets


def test_7_invalid_files_never_marked_completed():
    """7. A worker task whose file remains syntactically invalid is marked Failed, never Completed."""
    project_id = "reg-invalid-never-completed"
    coord = CoderCoordinator(
        project_id=project_id,
        context={"project_id": project_id, "max_syntax_repairs": 0},
        max_workers=2,
    )
    coord.register_specs(
        [
            {"path": "backend/app/models.py", "purpose": "ORM models", "depends_on": [], "required": True},
            {"path": "backend/app/main.py", "purpose": "FastAPI app", "depends_on": ["backend/app/models.py"], "required": True},
        ],
        base_file_budget=2048,
    )

    class _DummyLLM:
        name = "mock"
        model_name = "mock"

    def fake_call_with_retries(llm, *, attempts, budget, stage, target, prompt_for, accept=None, context=None, retry_context=None):
        if target == "backend/app/models.py":
            return "class User:\n    pass\n", [], None
        # Unrepairable syntax error with max_syntax_repairs=0
        return "def broken_endpoint(:\n", [], None

    summary = coord.execute_tasks(
        llm=_DummyLLM(),
        attempts=1,
        brief={},
        feedback=None,
        call_with_retries_fn=fake_call_with_retries,
        interface_lines_fn=lambda p, c: [],
        existing_file_reader=lambda pid, rel: "",
        content_accept_fn=lambda payload, exp: "",
        recover_tail_fn=lambda c: None,
        python_parses_fn=lambda c: True,
        checkpoint_file_fn=lambda ctx, pid, rel, content: workspace_service.write_file(pid, rel, content),
        should_stop_fn=lambda: False,
        note_progress_fn=lambda ctx, msg: None,
        prompt_feedback_fn=lambda fb: "",
        can_continue_json_fn=lambda ex: False,
        stop_kinds=set(),
        single_file_repair_fn=None,
    )
    tasks_by_path = {t["path"]: t for t in summary["tasks"]}
    assert tasks_by_path["backend/app/models.py"]["status"] == "completed"
    assert tasks_by_path["backend/app/models.py"]["ui_state"] == "Completed"
    assert tasks_by_path["backend/app/main.py"]["status"] == "failed"
    assert tasks_by_path["backend/app/main.py"]["ui_state"] == "Failed"
    assert "backend/app/main.py" not in coord.completed_files


def test_8_automatic_repair_followed_by_ast_parsing():
    """8. Coordinator repairs syntax + preserves syntax fix even when a contract warning initially co-occurs."""
    project_id = "reg-auto-repair-ast"
    coord = CoderCoordinator(
        project_id=project_id,
        context={"project_id": project_id, "max_syntax_repairs": 2},
        max_workers=1,
    )
    coord.register_specs(
        [
            {"path": "backend/app/models.py", "purpose": "ORM models", "depends_on": [], "required": True},
            {"path": "backend/app/main.py", "purpose": "FastAPI app", "depends_on": ["backend/app/models.py"], "required": True},
        ],
        base_file_budget=2048,
    )

    class _DummyLLM:
        name = "mock"
        model_name = "mock"

    # Exactly reproduces TaskNest failure: extra ')' + `from . import models`
    broken_main = (
        "from fastapi import FastAPI, HTTPException\n"
        "from . import models\n\n"
        "app = FastAPI()\n\n"
        "@app.get('/items/{item_id}')\n"
        "def read_item(item_id: int):\n"
        "    if item_id < 0:\n"
        "        raise HTTPException(status_code=404, detail='Not found'))\n"
        "    return {'id': item_id}\n"
    )

    def fake_call_with_retries(llm, *, attempts, budget, stage, target, prompt_for, accept=None, context=None, retry_context=None):
        if target == "backend/app/models.py":
            return "class Item:\n    pass\n", [], None
        return broken_main, [], None

    summary = coord.execute_tasks(
        llm=_DummyLLM(),
        attempts=1,
        brief={},
        feedback=None,
        call_with_retries_fn=fake_call_with_retries,
        interface_lines_fn=lambda p, c: [],
        existing_file_reader=lambda pid, rel: "",
        content_accept_fn=lambda payload, exp: "",
        recover_tail_fn=lambda c: None,
        python_parses_fn=lambda c: True,
        checkpoint_file_fn=lambda ctx, pid, rel, content: workspace_service.write_file(pid, rel, content),
        should_stop_fn=lambda: False,
        note_progress_fn=lambda ctx, msg: None,
        prompt_feedback_fn=lambda fb: "",
        can_continue_json_fn=lambda ex: False,
        stop_kinds=set(),
        single_file_repair_fn=None,
    )
    tasks_by_path = {t["path"]: t for t in summary["tasks"]}
    assert tasks_by_path["backend/app/main.py"]["status"] == "completed"
    assert tasks_by_path["backend/app/main.py"]["ui_state"] == "Completed"
    saved_main = workspace_service.read_file(project_id, "backend/app/main.py")
    ast.parse(saved_main)


def test_9_fastapi_application_import_after_repair():
    """9. After unified recovery pipeline runs, the FastAPI application imports cleanly in a subprocess."""
    project_id = "reg-fastapi-import-after-repair"
    p_dir = workspace_service.project_dir(project_id)
    if p_dir.exists():
        shutil.rmtree(p_dir)

    workspace_service.write_file(
        project_id,
        "backend/app/models.py",
        (
            "from sqlalchemy import Column, Integer, String\n"
            "from .database import Base\n\n"
            "class User(Base):\n"
            "    __tablename__ = 'users'\n"
            "    id = Column(Integer, primary_key=True)\n"
            "    email = Column(String(255), unique=True, nullable=False)\n"
            "    hashed_password = Column(String(255), nullable=False)\n"
        ),
    )
    workspace_service.write_file(
        project_id,
        "backend/app/schemas.py",
        (
            "from pydantic import BaseModel\n\n"
            "class UserRead(BaseModel):\n"
            "    id: int\n"
            "    email: str\n"
        ),
    )
    workspace_service.write_file(
        project_id,
        "backend/app/auth.py",
        (
            "from passlib.context import CryptContext\n"
            "from jose import JWTError, jwt\n"
            "from .models import User\n\n"
            "pwd_context = CryptContext(schemes=['bcrypt'], deprecated='auto')\n"
            "def get_user_by_username(username: str):\n"
            "    raise NotImplementedError('stub')\n"
        ),
    )

    broken_main = (
        "from fastapi import FastAPI, HTTPException\n"
        "from . import models, schemas, auth\n"
        "app = FastAPI(title='TaskNest')\n"
        "@app.get('/health')\n"
        "def health():\n"
        "    return {'status': 'ok'})\n"
    )

    recovery = run_recovery_pipeline(
        project_id,
        user_request="Build TaskNest AI Project & Team Management Platform",
        plan={"project_objective": "TaskNest SaaS"},
        unrepaired_files={"backend/app/main.py": broken_main},
        synthesize_contract_files=True,
    )
    assert recovery["precheck"]["status"] == "PASS", recovery["precheck"]
    assert "backend/app/main.py" in recovery["files_on_disk"]
    assert "backend/app/database.py" in recovery["files_on_disk"]


def test_10_preservation_of_valid_files_during_repair():
    """10. Valid completed files on disk are preserved intact while only broken/missing files are repaired."""
    project_id = "reg-preserve-valid-files"
    p_dir = workspace_service.project_dir(project_id)
    if p_dir.exists():
        shutil.rmtree(p_dir)

    sentinel_readme = "# TaskNest Custom Sentinel README\nPreserved verbatim.\n"
    sentinel_schemas = (
        "# SENTINEL_SCHEMA_MARKER\n"
        "from pydantic import BaseModel\n\n"
        "class ProjectCreate(BaseModel):\n"
        "    name: str\n"
    )
    workspace_service.write_file(project_id, "README.md", sentinel_readme)
    workspace_service.write_file(project_id, "backend/app/schemas.py", sentinel_schemas)
    workspace_service.write_file(
        project_id,
        "backend/app/models.py",
        (
            "from sqlalchemy import Column, Integer, String\n"
            "from .database import Base\n\n"
            "class Project(Base):\n"
            "    __tablename__ = 'projects'\n"
            "    id = Column(Integer, primary_key=True)\n"
            "    name = Column(String(100), nullable=False)\n"
        ),
    )

    broken_main = (
        "from fastapi import FastAPI\n"
        "from . import models, schemas\n"
        "app = FastAPI(title='TaskNest'))\n"
    )
    run_recovery_pipeline(
        project_id,
        user_request="Build TaskNest AI Project Management Platform",
        plan={"project_objective": "TaskNest"},
        unrepaired_files={"backend/app/main.py": broken_main},
        synthesize_contract_files=True,
    )

    assert workspace_service.read_file(project_id, "README.md") == sentinel_readme
    assert "# SENTINEL_SCHEMA_MARKER" in workspace_service.read_file(project_id, "backend/app/schemas.py")
    ast.parse(workspace_service.read_file(project_id, "backend/app/main.py"))
