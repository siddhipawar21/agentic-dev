from app.memory.service import memory_service
from app.utils.paths import PathTraversalError, safe_workspace_path
from pathlib import Path
import pytest


def test_store_and_search_memory():
    mid = memory_service.store_memory(
        "Authentication should use token headers",
        project_id="p1",
        session_id="s1",
        agent="planner",
        memory_type="requirement",
    )
    got = memory_service.retrieve_memory(mid)
    assert got is not None
    assert "Authentication" in got["content"]
    hits = memory_service.search_semantic_memory("token authentication", project_id="p1")
    assert any(h["id"] == mid for h in hits)
    assert memory_service.delete_memory(mid) is True


def test_sqlite_and_chroma_survive_backend_reopen():
    from app.config import get_settings
    from app.models.db import MemoryMetadata, get_db, init_db, reset_engine

    mid = memory_service.store_memory(
        "Run 1: Student API using JWT. StudentStore plus pytest and README.",
        project_id="persist-proj",
        session_id="persist-sess",
        agent="planner",
        memory_type="plan",
    )
    db = get_db()
    try:
        assert db.get(MemoryMetadata, mid) is not None
    finally:
        db.close()

    reset_engine()
    init_db()

    db = get_db()
    try:
        row = db.get(MemoryMetadata, mid)
        assert row is not None
        assert "JWT" in (row.summary or "")
    finally:
        db.close()

    got = memory_service.retrieve_memory(mid)
    assert got is not None
    assert "StudentStore" in got["content"]
    assert get_settings().sqlite_path.exists() or get_settings().sqlite_path.parent.exists()
    assert get_settings().chroma_dir.exists()


def test_path_traversal_blocked(tmp_path):
    with pytest.raises(PathTraversalError):
        safe_workspace_path(tmp_path, "../etc/passwd")
