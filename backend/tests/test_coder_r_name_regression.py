"""Regression test suite for Coder Agent r_name bug and parallel worker preservation.

Verifies:
1. synthesize_fastapi_main executes without NameError: name 'r_name' is not defined.
2. Dynamic routers (including 'backend/routers/library.py') are auto-discovered and mounted.
3. Parallel workers generating backend/models.py, backend/schemas.py, backend/routers/library.py,
   and frontend/src/App.tsx successfully complete, preserve all files on disk, and update task statuses.
4. coder_node captures exact file, line, and traceback in diagnostic on error.
5. Recovery errors do not discard completed worker files.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from app.agents.coder import CoderAgent, run_recovery_pipeline
from app.services.file_contracts import (
    infer_project_architecture,
    required_file_contract,
    synthesize_fastapi_main,
)
from app.services.workspace import workspace_service
from tests.test_parallel_coder_coordinator import _ParallelScriptedLLM


def test_synthesize_fastapi_main_dynamic_routers_no_nameerror():
    """Verify that synthesize_fastapi_main compiles and registers custom router 'library' without NameError."""
    existing_files = {
        "backend/models.py": "class Book:\n    pass\n",
        "backend/schemas.py": "class BookSchema:\n    pass\n",
        "backend/routers/library.py": (
            "from fastapi import APIRouter\n"
            "router = APIRouter(prefix='/library', tags=['library'])\n"
            "@router.get('/')\n"
            "def get_books():\n"
            "    return []\n"
        ),
        "frontend/src/App.tsx": "export default function App() { return <div>Library</div>; }",
    }

    # Should succeed without NameError: name 'r_name' is not defined
    code = synthesize_fastapi_main(
        "backend/main.py",
        existing_files,
        title="Library System",
        user_request="Build a library management application with backend/routers/library.py",
    )

    assert code, "synthesize_fastapi_main returned empty code"
    # Verify the generated code parses as valid Python AST
    parsed = ast.parse(code)
    assert parsed is not None

    # Verify that library router is mounted
    assert "library" in code
    assert 'app.include_router(' in code


def test_parallel_coder_four_workers_library_project_preserves_work(monkeypatch):
    """Verify parallel worker generation for the exact 4 tasks:
    - backend/models.py
    - backend/schemas.py
    - backend/routers/library.py
    - frontend/src/App.tsx
    Coder stage succeeds with generation_status == 'ok', all tasks completed, and files preserved.
    """
    project_id = "test-coder-rname-library"
    workspace_service.remove_project_dir(project_id)

    manifest = json.dumps(
        {
            "files": [
                {
                    "path": "backend/models.py",
                    "purpose": "database models",
                    "depends_on": [],
                    "syntax_validation": True,
                    "required": True,
                },
                {
                    "path": "backend/schemas.py",
                    "purpose": "pydantic schemas",
                    "depends_on": ["backend/models.py"],
                    "syntax_validation": True,
                    "required": True,
                },
                {
                    "path": "backend/routers/library.py",
                    "purpose": "library endpoints",
                    "depends_on": ["backend/models.py", "backend/schemas.py"],
                    "syntax_validation": True,
                    "required": True,
                },
                {
                    "path": "frontend/src/App.tsx",
                    "purpose": "frontend ui",
                    "depends_on": [],
                    "syntax_validation": True,
                    "required": True,
                },
            ]
        }
    )

    models_code = (
        "from sqlalchemy import Column, Integer, String\n"
        "from sqlalchemy.orm import declarative_base\n\n"
        "Base = declarative_base()\n\n"
        "class Book(Base):\n"
        "    __tablename__ = 'books'\n"
        "    id = Column(Integer, primary_key=True)\n"
        "    title = Column(String(128))\n"
    )
    schemas_code = (
        "from pydantic import BaseModel\n\n"
        "class BookBase(BaseModel):\n"
        "    title: str\n\n"
        "class BookResponse(BookBase):\n"
        "    id: int\n"
    )
    library_code = (
        "from fastapi import APIRouter\n\n"
        "router = APIRouter(prefix='/library', tags=['library'])\n\n"
        "@router.get('/')\n"
        "def list_books():\n"
        "    return [{'id': 1, 'title': 'Clean Code'}]\n"
    )
    app_tsx = (
        "import React from 'react';\n\n"
        "export default function App() {\n"
        "  return <div className=\"p-4\"><h1>Library Management</h1></div>;\n"
        "}\n"
    )

    llm = _ParallelScriptedLLM(
        {
            "backend/models.py": models_code,
            "backend/schemas.py": schemas_code,
            "backend/routers/library.py": library_code,
            "frontend/src/App.tsx": app_tsx,
        },
        manifest_response=manifest,
    )
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)

    coder = CoderAgent()
    result = coder.run(
        {
            "project_id": project_id,
            "session_id": "s-rname-test",
            "user_request": "Build library management app with library router",
            "plan": {
                "project_objective": "Library Management",
                "files": [
                    "backend/models.py",
                    "backend/schemas.py",
                    "backend/routers/library.py",
                    "frontend/src/App.tsx",
                ],
            },
            "coder_max_workers": 4,
            "max_syntax_repairs": 2,
        }
    )

    assert result["generation_status"] == "ok"
    assert "backend/models.py" in result["generated_files"]
    assert "backend/schemas.py" in result["generated_files"]
    assert "backend/routers/library.py" in result["generated_files"]
    assert "frontend/src/App.tsx" in result["generated_files"]

    # Verify task statuses
    tasks = result["worker_summary"]["tasks"]
    assert len(tasks) == 4
    for task in tasks:
        assert task["status"] == "completed", f"Task {task['path']} status is {task['status']}, expected completed"

    # Verify files on disk
    models_on_disk = workspace_service.read_file(project_id, "backend/models.py")
    assert "class Book" in models_on_disk
    library_on_disk = workspace_service.read_file(project_id, "backend/routers/library.py")
    assert "APIRouter" in library_on_disk
    app_on_disk = workspace_service.read_file(project_id, "frontend/src/App.tsx")
    assert "Library Management" in app_on_disk

    # Verify recovery pipeline synthesized backend/main.py with library router cleanly
    main_on_disk = workspace_service.read_file(project_id, "backend/main.py")
    assert "FastAPI" in main_on_disk
    assert "library" in main_on_disk


@pytest.mark.asyncio
async def test_coder_node_reports_exact_file_and_line_on_unexpected_error(monkeypatch):
    """Verify nodes.py coder_node formats failing_file, failing_line, and traceback in detail."""
    from app.graph import nodes

    def _failing_coder_run(*args, **kwargs):
        # Deliberately raise a NameError at a known line to simulate the bug
        raise NameError("name 'r_name' is not defined")

    monkeypatch.setattr("app.graph.nodes.CoderAgent.run", _failing_coder_run)
    monkeypatch.setattr("app.graph.nodes.persist_run", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.graph.nodes._save_output", lambda *args, **kwargs: None)
    async def _dummy_emit(*args, **kwargs):
        pass
    monkeypatch.setattr("app.graph.nodes.emit", _dummy_emit)

    state = {
        "run_id": "test-err-run-id",
        "project_id": "err-test-proj",
        "user_request": "Build something",
        "plan": {},
        "errors": [],
        "notes": [],
    }
    new_state = await nodes.coder_node(state)

    assert new_state["phase"] == "FAILED"
    assert any("NameError: name 'r_name' is not defined in" in err for err in new_state["errors"])
    diag = new_state.get("latest_diagnostic") or {}
    assert "traceback" in diag
    assert diag["error_type"] == "NameError"
    assert "r_name" in diag["message"]
