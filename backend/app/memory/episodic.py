from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from app.models.db import AgentEvent, DevSession, EvaluationResult, WorkflowRun, get_db


class EpisodicMemory:
    """SQLite chronological development memory."""

    def record_event(
        self,
        *,
        run_id: str,
        session_id: str,
        project_id: str,
        agent: str,
        event: str,
        status: str = "",
        iteration: int = 0,
        payload: dict[str, Any] | None = None,
    ) -> AgentEvent:
        db = get_db()
        try:
            row = AgentEvent(
                run_id=run_id,
                session_id=session_id,
                project_id=project_id,
                agent=agent,
                event=event,
                status=status,
                iteration=iteration,
                payload=payload,
                timestamp=datetime.now(timezone.utc),
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            return row
        finally:
            db.close()

    def list_events(
        self,
        *,
        project_id: str | None = None,
        session_id: str | None = None,
        agent: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[AgentEvent]:
        db = get_db()
        try:
            stmt = select(AgentEvent).order_by(AgentEvent.timestamp.desc())
            if project_id:
                stmt = stmt.where(AgentEvent.project_id == project_id)
            if session_id:
                stmt = stmt.where(AgentEvent.session_id == session_id)
            if agent:
                stmt = stmt.where(AgentEvent.agent == agent)
            stmt = stmt.offset(offset).limit(limit)
            return list(db.scalars(stmt))
        finally:
            db.close()

    def recent_context(self, project_id: str, limit: int = 20) -> list[dict[str, Any]]:
        events = self.list_events(project_id=project_id, limit=limit)
        return [
            {
                "agent": e.agent,
                "event": e.event,
                "status": e.status,
                "iteration": e.iteration,
                "timestamp": e.timestamp.isoformat(),
                "payload_summary": _summarize(e.payload),
            }
            for e in events
        ]

    def sessions_for_project(self, project_id: str) -> list[DevSession]:
        db = get_db()
        try:
            stmt = select(DevSession).where(DevSession.project_id == project_id).order_by(DevSession.created_at.desc())
            return list(db.scalars(stmt))
        finally:
            db.close()

    def runs_for_project(self, project_id: str) -> list[WorkflowRun]:
        db = get_db()
        try:
            stmt = select(WorkflowRun).where(WorkflowRun.project_id == project_id).order_by(WorkflowRun.created_at.desc())
            return list(db.scalars(stmt))
        finally:
            db.close()

    def evaluations_for_run(self, run_id: str) -> list[EvaluationResult]:
        db = get_db()
        try:
            stmt = (
                select(EvaluationResult)
                .where(EvaluationResult.run_id == run_id)
                .order_by(EvaluationResult.iteration.asc())
            )
            return list(db.scalars(stmt))
        finally:
            db.close()


def _summarize(payload: dict[str, Any] | None) -> str:
    if not payload:
        return ""
    from app.utils.security import redact_sensitive

    return redact_sensitive(str(payload)[:400])


episodic_memory = EpisodicMemory()
