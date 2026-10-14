from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address

from app import __version__
from app.api.assistant import router as assistant_router
from app.api.auth import router as auth_router
from app.api.eval_routes import router as eval_router
from app.api.evaluation import router as memory_router
from app.api.health import router as health_router
from app.api.projects import router as projects_router
from app.api.runtime import router as runtime_router
from app.api.workflow import router as workflow_router
from app.auth.session import read_session
from app.config import get_settings
from app.logging_config import configure_logging
from app.memory.semantic import semantic_memory
from app.models.db import init_db
from app.services.workspace import workspace_service

settings = get_settings()
configure_logging(settings.log_level)
limiter = Limiter(key_func=get_remote_address, default_limits=[settings.request_rate_limit])


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    settings.chroma_dir.mkdir(parents=True, exist_ok=True)
    settings.workspace_root.mkdir(parents=True, exist_ok=True)
    _ = semantic_memory
    _ = workspace_service
    yield
    from app.runtime.service import runtime_service

    runtime_service.stop_all()


app = FastAPI(
    title="Multi-Agent AI Software Development Platform",
    description="FastAPI + LangGraph orchestrator with Planner, Coder, Tester, Reviewer, dual memory, and evaluation harness.",
    version=__version__,
    lifespan=lifespan,
)
app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(status_code=429, content={"detail": "Too many requests"})


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "An internal error occurred. Details are in server logs."})


@app.middleware("http")
async def require_authentication(request: Request, call_next):
    if request.method == "OPTIONS":
        return await call_next(request)

    path = request.url.path

    if (
        path in {"/health", "/docs", "/redoc", "/openapi.json"}
        or path.startswith("/api/auth/")
    ):
        return await call_next(request)

    cfg = get_settings()

    if not cfg.auth_required or cfg.app_env == "test":
        return await call_next(request)

    user = read_session(request)

    if not user:
        return JSONResponse(
            status_code=401,
            content={"detail": "Authentication required"},
        )

    request.state.user = user
    return await call_next(request)




app.include_router(health_router)
app.include_router(auth_router)
app.include_router(projects_router)
app.include_router(workflow_router)
app.include_router(runtime_router)
app.include_router(memory_router)
app.include_router(eval_router)
app.include_router(assistant_router)
