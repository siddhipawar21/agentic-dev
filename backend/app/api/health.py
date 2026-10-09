from fastapi import APIRouter

from app import __version__
from app.config import get_settings
from app.models.schemas import HealthOut
from app.services.docker_svc import docker_service
from app.services.github import github_service
from app.services.workflow import stats

router = APIRouter()


@router.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    settings = get_settings()
    if settings.demo_mode:
        msg = "DEMO MODE (internal test configuration)"
    elif settings.llm_configured:
        msg = "OpenAI configured"
    else:
        msg = "LLM provider not configured"
    sqlite_ok = settings.sqlite_path.parent.exists()
    chroma_ok = settings.chroma_dir.exists()
    from app.auth.google import google_configured
    try:
        from app.memory.semantic import semantic_memory

        chroma_ok = bool(semantic_memory._collection)
    except Exception:
        chroma_ok = False
    return HealthOut(
        status="ok",
        demo_mode=settings.effective_demo_mode,
        llm_configured=settings.llm_configured,
        llm_message=msg,
        version=__version__,
        memory_storage_mode=settings.memory_storage_mode,
        sqlite_connected=sqlite_ok,
        chroma_connected=chroma_ok,
        google_oauth_configured=google_configured(),
        auth_required=settings.auth_required and settings.app_env != "test",
        isolation_mode=str(docker_service.status().get("mode") or "RESTRICTED_LOCAL_MODE"),
    )


@router.get("/api/memory/status")
def memory_status() -> dict:
    settings = get_settings()
    sqlite_ok = settings.sqlite_path.exists() or settings.sqlite_path.parent.exists()
    chroma_ok = settings.chroma_dir.exists()
    cloud_ready = False
    return {
        "mode": settings.memory_storage_mode,
        "sqlite": {
            "kind": "episodic",
            "connected": sqlite_ok,
            "path": str(settings.sqlite_path),
            "hosting": "local",
        },
        "chromadb": {
            "kind": "semantic",
            "connected": chroma_ok,
            "path": str(settings.chroma_dir),
            "hosting": "local",
        },
        "cloud": {
            "enabled": settings.memory_storage_mode == "cloud",
            "ready": cloud_ready,
            "message": "Cloud memory is architected but not enabled. Data stays on this machine.",
        },
    }


@router.get("/api/stats")
def get_stats() -> dict:
    return stats()


@router.get("/api/integrations")
def integrations() -> dict:
    settings = get_settings()
    return {
        "llm": {
            "provider": settings.llm_provider,
            "model": settings.model_name,
            "configured": settings.llm_configured,
            "demo_mode": settings.effective_demo_mode,
            "message": "LLM provider not configured" if not settings.llm_configured else "configured",
        },
        "github": github_service.status(),
        "docker": docker_service.status(),
        "creation": {"tools": __import__("app.creation.providers", fromlist=["provider_status"]).provider_status()},
        "memory_storage_mode": settings.memory_storage_mode,
    }
