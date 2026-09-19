"""Docker sandbox configuration. Commands are never executed without an allowlist."""

from app.config import get_settings


class DockerService:
    def status(self) -> dict:
        settings = get_settings()
        return {
            "configured": bool(settings.docker_host.strip()),
            "image": settings.docker_sandbox_image,
            "message": (
                "Docker host configured for optional sandboxed execution"
                if settings.docker_host.strip()
                else "Docker host not configured. Tests run in a restricted local subprocess."
            ),
        }


docker_service = DockerService()
