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


def test_path_traversal_blocked(tmp_path):
    with pytest.raises(PathTraversalError):
        safe_workspace_path(tmp_path, "../etc/passwd")
