"""Project identity, continuity, and safe cleanup.

Relationships use the project id. Renaming a project does not move runs,
files, memory, or runtime records.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, select

from app.models.db import (
    AgentEvent,
    AgentOutput,
    DevSession,
    EvaluationResult,
    MemoryMetadata,
    Project,
    WorkflowRun,
    get_db,
)
from app.services.execution import is_active
from app.services.workflow import create_project, get_project, list_runs_for_project, request_cancel, start_workflow
from app.services.workspace import workspace_service

REQUIREMENT_KINDS = {
    "feature": "New functional requirement",
    "bugfix": "Bug fix",
    "ui": "UI improvement",
    "performance": "Performance improvement",
    "security": "Security improvement",
    "integration": "New integration",
    "database": "Database change",
    "refactor": "Refactoring",
    "testing": "Testing improvement",
    "preview": "Deployment or preview change",
}


def _duplicate_name(name: str) -> str:
    try:
        return clean_project_name(f"{name} copy")[:200]
    except ValueError:
        return "Project copy"


def clean_project_name(name: str) -> str:
    cleaned = " ".join(str(name or "").split())
    if not cleaned or len(cleaned) > 200:
        raise ValueError("Project name must be between 1 and 200 characters.")
    if any(char in cleaned for char in "\\/:\0") or ".." in cleaned or cleaned in {".", ".."}:
        raise ValueError("Project name cannot contain path characters.")
    return cleaned


def _touch(project: Project) -> None:
    project.updated_at = datetime.now(timezone.utc)


def update_project(project_id: str, fields: dict) -> Project:
    db = get_db()
    try:
        project = db.get(Project, project_id)
        if not project:
            raise ValueError("Project not found")
        if "name" in fields and fields["name"] is not None:
            project.name = clean_project_name(fields["name"])
        for key in ("description", "requirements", "technology_preferences", "evaluation_criteria"):
            if fields.get(key) is not None:
                setattr(project, key, str(fields[key]))
        if fields.get("pinned") is not None:
            project.pinned = bool(fields["pinned"])
        _touch(project)
        db.commit()
        db.refresh(project)
        return project
    finally:
        db.close()


def archive_project(project_id: str) -> Project:
    db = get_db()
    try:
        project = db.get(Project, project_id)
        if not project:
            raise ValueError("Project not found")
        project.archived_at = datetime.now(timezone.utc)
        _touch(project)
        db.commit()
        db.refresh(project)
        return project
    finally:
        db.close()


def restore_project(project_id: str) -> Project:
    db = get_db()
    try:
        project = db.get(Project, project_id)
        if not project:
            raise ValueError("Project not found")
        project.archived_at = None
        _touch(project)
        db.commit()
        db.refresh(project)
        return project
    finally:
        db.close()


def duplicate_project(project_id: str, owner_id: str) -> Project:
    source = get_project(project_id)
    if not source:
        raise ValueError("Project not found")
    copy = create_project(
        {
            "owner_id": owner_id,
            "name": _duplicate_name(source.name),
            "description": source.description,
            "requirements": source.requirements,
            "technology_preferences": source.technology_preferences,
            "evaluation_criteria": source.evaluation_criteria,
            "repository": "",
            "max_iterations": source.max_iterations,
            "user_request": source.requirements or source.description or source.name,
        }
    )
    db = get_db()
    try:
        row = db.get(Project, copy.id)
        if row:
            row.source_project_id = source.id
            row.description = (
                f"{row.description}\n\nDuplicated from project {source.id}. "
                "Workflow history and memory were not copied. Generated files were copied when they were safe to copy."
            ).strip()
            db.commit()
            db.refresh(row)
            copy = row
    finally:
        db.close()
    workspace_service.copy_files(source.id, copy.id)
    return get_project(copy.id) or copy


def delete_project(project_id: str) -> None:
    runs = list_runs_for_project(project_id)
    for run in runs:
        if run.status in {"queued", "running", "awaiting_plan_approval"} or is_active(run.id):
            request_cancel(run.id)
    if any(is_active(run.id) for run in runs):
        raise PermissionError("A workflow is still stopping. Retry deletion after it is cancelled.")
    try:
        from app.runtime.service import runtime_service

        runtime_service.stop(project_id)
    except Exception:
        pass
    db = get_db()
    try:
        run_ids = [run.id for run in runs]
        if run_ids:
            db.execute(delete(AgentEvent).where(AgentEvent.run_id.in_(run_ids)))
            db.execute(delete(AgentOutput).where(AgentOutput.run_id.in_(run_ids)))
            db.execute(delete(EvaluationResult).where(EvaluationResult.run_id.in_(run_ids)))
            db.execute(delete(WorkflowRun).where(WorkflowRun.id.in_(run_ids)))
        db.execute(delete(DevSession).where(DevSession.project_id == project_id))
        memory_ids = list(db.scalars(select(MemoryMetadata.id).where(MemoryMetadata.project_id == project_id)))
        db.execute(delete(MemoryMetadata).where(MemoryMetadata.project_id == project_id))
        project = db.get(Project, project_id)
        if project:
            db.delete(project)
        db.commit()
    finally:
        db.close()
    for memory_id in memory_ids:
        try:
            from app.memory.semantic import semantic_memory

            semantic_memory._collection.delete(ids=[memory_id])
        except Exception:
            pass
    workspace_service.remove_project_dir(project_id)


async def continue_project(project_id: str, user_request: str, requirement_kind: str) -> WorkflowRun:
    kind = requirement_kind.strip().lower()
    if kind not in REQUIREMENT_KINDS:
        raise ValueError("Unsupported requirement kind.")
    label = REQUIREMENT_KINDS[kind]
    db = get_db()
    try:
        project = db.get(Project, project_id)
        if not project:
            raise ValueError("Project not found")
        if project.archived_at is not None:
            raise PermissionError("Restore this project before continuing it.")
        existing = workspace_service.existing_files(project_id)
        note = f"[{label}] {user_request.strip()}"
        project.requirements = f"{project.requirements}\n\n{note}".strip()
        _touch(project)
        db.commit()
        db.refresh(project)
        project_snapshot = project
    finally:
        db.close()
    preface = ""
    if existing:
        preface = (
            "Continue the existing project. Inspect the current files and change only what this requirement needs. "
            "Do not rebuild unrelated features. Existing files: "
            + ", ".join(existing[:40])
            + "\n\n"
        )
    return await start_workflow(project_snapshot, preface + user_request.strip(), None, None)


def compare_runs(project_id: str, left_id: str, right_id: str) -> dict:
    from app.services.workflow import get_run, run_outputs

    left = get_run(left_id)
    right = get_run(right_id)
    if not left or not right or left.project_id != project_id or right.project_id != project_id:
        raise ValueError("Both runs must belong to this project.")

    def files_for(run_id: str) -> list[str] | None:
        outputs = [row for row in run_outputs(run_id) if row.agent == "coder"]
        if not outputs:
            return None
        recorded = outputs[-1].output.get("generated_files")
        if not isinstance(recorded, list):
            return None
        return [str(item) for item in recorded]

    left_files = files_for(left.id)
    right_files = files_for(right.id)
    left_set = set(left_files or [])
    right_set = set(right_files or [])
    return {
        "project_id": project_id,
        "left": {"id": left.id, "status": left.status, "phase": left.phase, "files_recorded": left_files is not None},
        "right": {"id": right.id, "status": right.status, "phase": right.phase, "files_recorded": right_files is not None},
        "added": sorted(right_set - left_set) if left_files is not None and right_files is not None else [],
        "removed": sorted(left_set - right_set) if left_files is not None and right_files is not None else [],
        "unchanged": sorted(left_set & right_set) if left_files is not None and right_files is not None else [],
        "note": "File comparison uses the coder output recorded for each run. Missing history is reported as not recorded.",
    }
