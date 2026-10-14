from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application settings
    app_env: Literal["development", "production", "test"] = "development"
    demo_mode: bool = False
    auth_required: bool = True
    log_level: str = "INFO"

    # AI provider settings
    openai_api_key: str = ""
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    model_name: str = "gemini-2.5-flash"
    llm_provider: str = "gemini"

    # Database and storage
    database_url: str = "sqlite:///./data/sqlite/episodic.db"
    chroma_path: str = "./data/chroma"
    generated_projects_path: str = "./generated_projects"

    # Backend settings
    backend_host: str = "0.0.0.0"
    backend_port: int = 18765

    cors_origins: str = (
        "http://localhost:43123,"
        "http://127.0.0.1:43123"
    )

    max_iterations: int = Field(default=3, ge=1, le=10)
    request_rate_limit: str = "60/minute"

    # GitHub integration
    github_token: str = ""
    github_default_org: str = ""

    # Docker and execution settings
    docker_host: str = ""
    docker_sandbox_image: str = "python:3.12-slim"
    prefer_docker: bool = False

    max_concurrent_runs: int = Field(default=3, ge=1, le=20)
    max_generated_files: int = Field(default=80, ge=8, le=400)
    max_file_bytes: int = Field(default=524288, ge=4096)
    max_log_bytes: int = Field(default=200000, ge=4096)

    # Authentication and sessions
    session_secret: str = ""
    session_ttl_hours: int = Field(default=168, ge=1, le=720)

    # Google OAuth
    google_client_id: str = ""
    google_client_secret: str = ""

    google_redirect_uri: str = (
        "http://127.0.0.1:18765/api/auth/google/callback"
    )

    frontend_url: str = "http://127.0.0.1:43123"

    # Memory settings
    memory_storage_mode: Literal["local", "cloud"] = "local"

    # Preview settings
    preview_start_timeout: int = Field(default=30, ge=5, le=120)

    # Optional media integrations
    image_api_key: str = ""
    audio_api_key: str = ""
    video_api_key: str = ""

    @field_validator(
        "openai_api_key",
        "gemini_api_key",
        "openrouter_api_key",
        "github_token",
        "image_api_key",
        "audio_api_key",
        "video_api_key",
        "session_secret",
        "google_client_id",
        "google_client_secret",
        mode="before",
    )
    @classmethod
    def empty_as_blank(cls, value: object) -> str:
        return "" if value is None else str(value)

    @property
    def cors_origin_list(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]

    @property
    def sqlite_path(self) -> Path:
        if self.database_url.startswith("sqlite:///"):
            relative_path = self.database_url.replace(
                "sqlite:///", "", 1
            )

            path = Path(relative_path)

            if not path.is_absolute():
                path = ROOT / path

            return path

        return ROOT / "data" / "sqlite" / "episodic.db"

    @property
    def chroma_dir(self) -> Path:
        path = Path(self.chroma_path)

        return path if path.is_absolute() else ROOT / path

    @property
    def workspace_root(self) -> Path:
        path = Path(self.generated_projects_path)

        return path if path.is_absolute() else ROOT / path

    @property
    def llm_configured(self) -> bool:
        if self.demo_mode:
            return False

        provider = self.llm_provider.strip().lower()

        if provider == "gemini":
            return bool(self.gemini_api_key.strip())

        if provider == "openai":
            return bool(self.openai_api_key.strip())
        
        if provider == "openrouter":
            return bool(self.openrouter_api_key.strip())        

        return False

    @property
    def effective_demo_mode(self) -> bool:
        return bool(self.demo_mode)


@lru_cache
def get_settings() -> Settings:
    return Settings()