from fastapi import APIRouter

from app import __version__
from app.config import get_settings, listening_backend_port
from app.models.schemas import HealthOut
from app.services.docker_svc import docker_service
from app.services.github import github_service
from app.services.workflow import stats

router = APIRouter()


@router.get("/health", response_model=HealthOut)
@router.get("/api/health", response_model=HealthOut)
def health() -> HealthOut:
    settings = get_settings()
    if settings.llm_configured:
        provider = settings.llm_provider.strip().lower() or "unconfigured"
        model = settings.model_name
        msg = f"{provider} configured"
    else:
        provider = settings.llm_provider.strip().lower() or "unconfigured"
        model = settings.model_name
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
        llm_configured=settings.llm_configured,
        llm_message=msg,
        version=__version__,
        memory_storage_mode=settings.memory_storage_mode,
        sqlite_connected=sqlite_ok,
        chroma_connected=chroma_ok,
        google_oauth_configured=google_configured(),
        auth_required=settings.auth_required and settings.app_env != "test",
        isolation_mode=str(docker_service.status().get("mode") or "RESTRICTED_LOCAL_MODE"),
        backend_port=listening_backend_port(settings.backend_port),
        llm_provider=provider,
        llm_model=model,
        provider_ready=settings.provider_ready,
        configured_provider=settings.llm_provider.strip().lower(),
        configured_model=settings.model_name,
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


@router.get("/api/provider/diagnostics")
def provider_diagnostics(live: bool = False) -> dict:
    from app.services.provider_diag import provider_diagnostics as diagnose

    return diagnose(live=live)


@router.get("/api/integrations")
def integrations() -> dict:
    from app.agents.llm import get_all_stage_routes, get_stage_llm_usage_stats
    from app.services.serpapi_service import serpapi_service

    settings = get_settings()
    return {
        "llm": {
            "provider": settings.llm_provider,
            "model": settings.model_name,
            "configured": settings.llm_configured,
            "message": "LLM provider not configured" if not settings.llm_configured else "configured",
            "available_providers": {
                "openrouter": bool(settings.openrouter_api_key.strip()),
                "gemini": bool(settings.gemini_api_key.strip()),
                "openai": bool(settings.openai_api_key.strip()),
                "groq": bool(settings.groq_api_key.strip()),
                "cloudflare": bool(settings.cloudflare_api_token.strip() and settings.cloudflare_account_id.strip()),
            },
            "stage_routing": get_all_stage_routes(settings),
            "stage_usage": get_stage_llm_usage_stats(),
        },
        "serpapi": serpapi_service.diagnostics(),
        "github": github_service.status(),
        "docker": docker_service.status(),
        "creation": {"tools": __import__("app.creation.providers", fromlist=["provider_status"]).provider_status()},
        "memory_storage_mode": settings.memory_storage_mode,
    }
