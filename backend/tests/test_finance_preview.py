"""A project workspace stays isolated. Canned finance templates are not a product path."""

from __future__ import annotations

from pathlib import Path

from app.runtime.detect import detect_app_type
from app.services.workspace import workspace_service


def test_written_frontend_is_detected_without_a_template_module(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "static").mkdir()
    (tmp_path / "src" / "api.py").write_text(
        "from fastapi import FastAPI\nfrom fastapi.staticfiles import StaticFiles\napp = FastAPI()\napp.mount('/', StaticFiles(directory='static', html=True), name='ui')\n",
        encoding="utf-8",
    )
    (tmp_path / "static" / "index.html").write_text("<h1>Ledger</h1>", encoding="utf-8")
    detected = detect_app_type(tmp_path)
    assert detected["app_type"] == "fastapi"
    assert detected["preview_target"] == "frontend"


def test_one_project_write_does_not_change_another(tmp_path: Path):
    del tmp_path
    workspace_service.write_file("finance-a", "src/app.py", "VALUE = 'finance'\n")
    workspace_service.write_file("finance-b", "src/app.py", "VALUE = 'other'\n")
    workspace_service.write_file("finance-a", "README.md", "finance only\n")
    assert workspace_service.read_file("finance-b", "src/app.py") == "VALUE = 'other'\n"
    assert "README.md" not in workspace_service.existing_files("finance-b")
