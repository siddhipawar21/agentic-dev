"""Optional multimodal creation tools. Providers stay inactive without credentials."""

from __future__ import annotations

from typing import Any

from app.config import get_settings


class CreationProvider:
    name = "base"
    media = "unknown"

    def configured(self) -> bool:
        return False

    def generate(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "ok": False,
            "provider": self.name,
            "media": self.media,
            "configured": False,
            "message": f"{self.media} generation is not configured. No media was produced.",
            "demo_simulated": False,
        }


class ImageGenerationProvider(CreationProvider):
    name = "image"
    media = "image"

    def configured(self) -> bool:
        return bool(get_settings().image_api_key.strip())


class AudioGenerationProvider(CreationProvider):
    name = "audio"
    media = "audio"

    def configured(self) -> bool:
        return bool(get_settings().audio_api_key.strip())


class VideoGenerationProvider(CreationProvider):
    name = "video"
    media = "video"

    def configured(self) -> bool:
        return bool(get_settings().video_api_key.strip())


class PresentationGenerator(CreationProvider):
    name = "presentation"
    media = "presentation"


class DocumentGenerator(CreationProvider):
    name = "document"
    media = "document"


PROVIDERS: dict[str, CreationProvider] = {
    "image": ImageGenerationProvider(),
    "audio": AudioGenerationProvider(),
    "video": VideoGenerationProvider(),
    "presentation": PresentationGenerator(),
    "document": DocumentGenerator(),
}


def provider_status() -> list[dict[str, Any]]:
    return [
        {
            "name": p.name,
            "media": p.media,
            "configured": p.configured(),
            "active": p.configured(),
        }
        for p in PROVIDERS.values()
    ]


def run_creation_tasks(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = []
    for task in tasks:
        kind = str(task.get("type") or "").lower()
        provider = PROVIDERS.get(kind)
        if not provider:
            results.append({"ok": False, "message": f"Unknown creation tool {kind}", "demo_simulated": False})
            continue
        results.append(provider.generate(str(task.get("prompt") or "")))
    return results
