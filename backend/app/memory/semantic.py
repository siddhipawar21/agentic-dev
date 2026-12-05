from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import get_settings
from app.models.db import MemoryMetadata, get_db

logger = logging.getLogger(__name__)


class SemanticMemory:
    """ChromaDB vector memory for requirements, decisions, failures, and solutions."""

    def __init__(self) -> None:
        self._client = None
        self._collection = None

    def open(self) -> None:
        """Open Chroma on first use. Importing this module does not."""
        self._ensure()

    def _ensure(self) -> None:
        if self._collection is not None:
            return
        import chromadb

        settings = get_settings()
        settings.chroma_dir.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(settings.chroma_dir))
        self._collection = self._client.get_or_create_collection(
            name="project_semantic_memory",
            metadata={"hnsw:space": "cosine"},
        )

    def reopen(self) -> None:
        """Re-open the on-disk Chroma collection after a process restart."""
        self._client = None
        self._collection = None
        self._ensure()

    def store_memory(
        self,
        content: str,
        *,
        project_id: str,
        session_id: str = "",
        agent: str = "system",
        memory_type: str = "general",
        extra: dict[str, Any] | None = None,
    ) -> str:
        self._ensure()
        mem_id = uuid.uuid4().hex
        metadata: dict[str, Any] = {
            "project_id": project_id,
            "session_id": session_id,
            "agent": agent,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "memory_type": memory_type,
        }
        if extra:
            for k, v in extra.items():
                metadata[str(k)] = str(v)
        self._collection.add(ids=[mem_id], documents=[content], metadatas=[metadata])
        db = get_db()
        try:
            db.add(
                MemoryMetadata(
                    id=mem_id,
                    project_id=project_id,
                    session_id=session_id,
                    agent=agent,
                    memory_type=memory_type,
                    store="chroma",
                    summary=content[:500],
                )
            )
            db.commit()
        finally:
            db.close()
        return mem_id

    def retrieve_memory(self, memory_id: str) -> dict[str, Any] | None:
        self._ensure()
        result = self._collection.get(ids=[memory_id], include=["documents", "metadatas"])
        if not result["ids"]:
            return None
        return {
            "id": result["ids"][0],
            "content": result["documents"][0] if result["documents"] else "",
            "metadata": result["metadatas"][0] if result["metadatas"] else {},
        }

    def search_semantic_memory(
        self,
        query: str,
        *,
        project_id: str | None = None,
        session_id: str | None = None,
        agent: str | None = None,
        memory_type: str | None = None,
        n_results: int = 8,
    ) -> list[dict[str, Any]]:
        self._ensure()
        where: dict[str, Any] | None = None
        clauses: list[dict[str, Any]] = []
        if project_id:
            clauses.append({"project_id": project_id})
        if session_id:
            clauses.append({"session_id": session_id})
        if agent:
            clauses.append({"agent": agent})
        if memory_type:
            clauses.append({"memory_type": memory_type})
        if len(clauses) == 1:
            where = clauses[0]
        elif len(clauses) > 1:
            where = {"$and": clauses}

        kwargs: dict[str, Any] = {
            "query_texts": [query],
            "n_results": n_results,
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            kwargs["where"] = where
        try:
            result = self._collection.query(**kwargs)
        except Exception:
            logger.warning("semantic memory query failed for project_id=%s", project_id or "")
            if not project_id:
                return []
            try:
                result = self._collection.query(
                    query_texts=[query],
                    n_results=n_results,
                    where={"project_id": project_id},
                    include=["documents", "metadatas", "distances"],
                )
            except Exception:
                logger.warning("semantic memory query failed again for project_id=%s", project_id)
                return []

        items: list[dict[str, Any]] = []
        ids = (result.get("ids") or [[]])[0]
        docs = (result.get("documents") or [[]])[0]
        metas = (result.get("metadatas") or [[]])[0]
        dists = (result.get("distances") or [[]])[0]
        for i, mid in enumerate(ids):
            dist = dists[i] if i < len(dists) else None
            relevance = None if dist is None else max(0.0, 1.0 - float(dist))
            items.append(
                {
                    "id": mid,
                    "content": docs[i] if i < len(docs) else "",
                    "metadata": metas[i] if i < len(metas) else {},
                    "relevance": relevance,
                    "store": "chroma",
                }
            )
        if project_id:
            items = [
                item
                for item in items
                if str((item.get("metadata") or {}).get("project_id") or "") == project_id
            ]
        return items

    def delete_memory(self, memory_id: str) -> bool:
        self._ensure()
        self._collection.delete(ids=[memory_id])
        db = get_db()
        try:
            row = db.get(MemoryMetadata, memory_id)
            if row:
                db.delete(row)
                db.commit()
        finally:
            db.close()
        return True

    def list_by_project(self, project_id: str, limit: int = 50) -> list[dict[str, Any]]:
        self._ensure()
        result = self._collection.get(
            where={"project_id": project_id},
            include=["documents", "metadatas"],
            limit=limit,
        )
        items = []
        for i, mid in enumerate(result.get("ids") or []):
            items.append(
                {
                    "id": mid,
                    "content": result["documents"][i] if result.get("documents") else "",
                    "metadata": result["metadatas"][i] if result.get("metadatas") else {},
                    "relevance": None,
                    "store": "chroma",
                }
            )
        return items


semantic_memory = SemanticMemory()
