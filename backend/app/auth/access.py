from __future__ import annotations

from fastapi import HTTPException, Request

from app.auth.session import CurrentUser, read_session
from app.services.workflow import get_project, get_run


def current_user(request: Request) -> CurrentUser | None:
    user = getattr(request.state, "user", None)
    if user is not None:
        return user
    return read_session(request)


def actor_id(request: Request) -> str | None:
    user = current_user(request)
    return user.id if user else None


def can_access_project(project, user: CurrentUser | None) -> bool:
    if user is None:
        return True
    owner = (getattr(project, "owner_id", None) or "").strip()
    if not owner:
        return False
    return owner == user.id


def owned_project(request: Request, project_id: str):
    project = get_project(project_id)
    if not project or not can_access_project(project, current_user(request)):
        raise HTTPException(404, "Project not found")
    return project


def owned_run(request: Request, run_id: str):
    run = get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    owned_project(request, run.project_id)
    return run
