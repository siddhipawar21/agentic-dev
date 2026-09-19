"""Docker sandbox configuration. Commands are never executed without an allowlist."""

from app.config import get_settings
from app.runtime.docker_exec import docker_available


class DockerService:
    def status(self) -> dict:
        settings = get_settings()
        available = docker_available()
        configured = bool(settings.docker_host.strip()) or available
        if available and settings.prefer_docker:
            mode = "DOCKER_MODE"
            message = "Docker is available. Generated processes can run in containers."
        else:
            mode = "RESTRICTED_LOCAL_MODE"
            message = (
                "Execution: Restricted Local Mode. Docker is unavailable or not selected; "
                "supported demo projects run in a restricted local subprocess. "
                "This is not equivalent to Docker isolation."
            )
        return {
            "configured": configured,
            "available": available,
            "mode": mode,
            "image": settings.docker_sandbox_image,
            "prefer_docker": settings.prefer_docker,
            "message": message,
        }


docker_service = DockerService()
