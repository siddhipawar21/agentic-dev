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
    if settings.effective_demo_mode:
        msg = "LLM provider not configured" if not settings.openai_api_key.strip() else "DEMO MODE enabled"
        if settings.demo_mode:
            msg = "DEMO MODE"
    else:
        msg = "OpenAI configured"
    return HealthOut(
        status="ok",
        demo_mode=settings.effective_demo_mode,
        llm_configured=settings.llm_configured,
        llm_message=msg,
        version=__version__,
    )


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
    }
