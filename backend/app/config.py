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

    app_env: Literal["development", "production", "test"] = "development"
    demo_mode: bool = True
    log_level: str = "INFO"

    openai_api_key: str = ""
    model_name: str = "gpt-4o-mini"
    llm_provider: str = "openai"

    database_url: str = "sqlite:///./data/sqlite/episodic.db"
    chroma_path: str = "./data/chroma"
    generated_projects_path: str = "./generated_projects"

    backend_host: str = "0.0.0.0"
    backend_port: int = 18765
    cors_origins: str = "http://localhost:43123,http://127.0.0.1:43123"
    max_iterations: int = Field(default=3, ge=1, le=10)
    request_rate_limit: str = "60/minute"

    github_token: str = ""
    github_default_org: str = ""

    docker_host: str = ""
    docker_sandbox_image: str = "python:3.12-slim"
    prefer_docker: bool = False

    memory_storage_mode: Literal["local", "cloud"] = "local"
    preview_start_timeout: int = Field(default=30, ge=5, le=120)

    image_api_key: str = ""
    audio_api_key: str = ""
    video_api_key: str = ""

    @field_validator("openai_api_key", "github_token", "image_api_key", "audio_api_key", "video_api_key", mode="before")
    @classmethod
    def empty_as_blank(cls, v: object) -> str:
        return "" if v is None else str(v)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def sqlite_path(self) -> Path:
        if self.database_url.startswith("sqlite:///"):
            rel = self.database_url.replace("sqlite:///", "", 1)
            p = Path(rel)
            if not p.is_absolute():
                p = ROOT / p
            return p
        return ROOT / "data" / "sqlite" / "episodic.db"

    @property
    def chroma_dir(self) -> Path:
        p = Path(self.chroma_path)
        return p if p.is_absolute() else ROOT / p

    @property
    def workspace_root(self) -> Path:
        p = Path(self.generated_projects_path)
        return p if p.is_absolute() else ROOT / p

    @property
    def llm_configured(self) -> bool:
        return bool(self.openai_api_key.strip()) and not self.demo_mode

    @property
    def effective_demo_mode(self) -> bool:
        if self.demo_mode:
            return True
        return not bool(self.openai_api_key.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
