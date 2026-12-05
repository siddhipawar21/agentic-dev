from __future__ import annotations

import time
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse

from app.creation.providers import provider_status, run_creation_tasks
from app.auth.access import owned_project
from app.models.schemas import RuntimeProbeRequest
from app.runtime.detect import detect_app_type
from app.runtime.service import PreviewStartError, runtime_service
from app.services.workspace import workspace_service
from app.utils.paths import PathTraversalError, safe_workspace_path

router = APIRouter(tags=["runtime"])

_HOP = {
    "content-encoding",
    "transfer-encoding",
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "upgrade",
    "host",
    "cookie",
    "authorization",
    "set-cookie",
}


def _require_project(request: Request, project_id: str) -> None:
    owned_project(request, project_id)


@router.get("/api/runtime/{project_id}")
def runtime_status(request: Request, project_id: str) -> dict:
    _require_project(request, project_id)
    root = workspace_service.project_dir(project_id)
    detected = detect_app_type(root)
    status = runtime_service.status(project_id)
    status["detected"] = {k: detected[k] for k in ("app_type", "entry", "preview_path") if k in detected}
    return status


@router.post("/api/runtime/{project_id}/start")
def runtime_start(request: Request, project_id: str) -> dict:
    _require_project(request, project_id)
    try:
        return runtime_service.start(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PreviewStartError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/runtime/{project_id}/stop")
def runtime_stop(request: Request, project_id: str) -> dict:
    _require_project(request, project_id)
    return runtime_service.stop(project_id)


@router.post("/api/runtime/{project_id}/restart")
def runtime_restart(request: Request, project_id: str) -> dict:
    _require_project(request, project_id)
    runtime_service.stop(project_id)
    return runtime_service.start(project_id)


@router.get("/api/runtime/{project_id}/logs")
def runtime_logs(request: Request, project_id: str) -> dict:
    _require_project(request, project_id)
    return {"log": runtime_service.logs(project_id), "demo_simulated": False}


@router.get("/api/runtime/{project_id}/openapi")
async def runtime_openapi(request: Request, project_id: str) -> dict:
    _require_project(request, project_id)
    port = runtime_service.registered_port(project_id)
    if not port:
        raise HTTPException(409, "Application is not running")
    async with httpx.AsyncClient(timeout=5.0) as client:
        res = await client.get(f"http://127.0.0.1:{port}/openapi.json")
    if res.status_code >= 400:
        raise HTTPException(res.status_code, "OpenAPI document was not available from the generated app")
    return res.json()


@router.post("/api/runtime/{project_id}/probe")
async def runtime_probe(request: Request, project_id: str, body: RuntimeProbeRequest) -> dict:
    _require_project(request, project_id)
    port = runtime_service.registered_port(project_id)
    if not port:
        raise HTTPException(409, "Application is not running")
    path = body.path if body.path.startswith("/") else f"/{body.path}"
    url = f"http://127.0.0.1:{port}{path}"
    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=10.0) as client:
        res = await client.request(body.method.upper(), url, json=body.json_body, headers={"accept": "application/json"})
    ms = int((time.perf_counter() - t0) * 1000)
    try:
        parsed = res.json()
    except Exception:
        parsed = res.text[:8000]
    return {
        "request": {"method": body.method.upper(), "url": url, "path": path},
        "status_code": res.status_code,
        "elapsed_ms": ms,
        "response": parsed,
        "demo_simulated": False,
    }


@router.api_route("/api/runtime/{project_id}/proxy/{full_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
@router.api_route("/api/runtime/{project_id}/proxy", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
async def runtime_proxy(project_id: str, request: Request, full_path: str = "") -> Response:
    _require_project(request, project_id)
    static_root = runtime_service.static_root(project_id)
    if static_root:
        try:
            target = safe_workspace_path(Path(static_root), full_path or "index.html")
        except PathTraversalError as exc:
            raise HTTPException(404, "Static file not found") from exc
        if not target.is_file():
            raise HTTPException(404, "Static file not found")
        return FileResponse(target)
    port = runtime_service.registered_port(project_id)
    if not port:
        raise HTTPException(409, "Preview is available only for a registered generated application")
    qs = request.url.query
    url = f"http://127.0.0.1:{port}/{full_path}"
    if qs:
        url = f"{url}?{qs}"
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP}
    body = await request.body()
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        res = await client.request(request.method, url, content=body, headers=headers)
    out_headers = {k: v for k, v in res.headers.items() if k.lower() not in _HOP}
    return Response(content=res.content, status_code=res.status_code, headers=out_headers, media_type=res.headers.get("content-type"))


@router.get("/api/creation/tools")
def creation_tools() -> dict:
    return {"tools": provider_status(), "note": "Only configured providers can produce media. Nothing is fabricated."}


@router.post("/api/creation/generate")
def creation_generate(body: dict) -> dict:
    tasks = body.get("tasks") or []
    if not isinstance(tasks, list):
        raise HTTPException(400, "tasks must be a list")
    return {"results": run_creation_tasks(tasks)}
