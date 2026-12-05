import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Prioritize the repository-root .env file in live server runs so stale
        parent-shell environment variables cannot shadow user edits to .env,
        while allowing monkeypatch.setenv overrides in APP_ENV=test.
        """
        if os.environ.get("APP_ENV") == "test":
            return init_settings, env_settings, dotenv_settings, file_secret_settings
        return init_settings, dotenv_settings, env_settings, file_secret_settings

    # Application settings
    app_env: Literal["development", "production", "test"] = "development"
    auth_required: bool = True
    log_level: str = "INFO"

    # AI provider settings
    openai_api_key: str = ""
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    groq_api_key: str = ""
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    serpapi_api_key: str = ""
    model_name: str = "gemini-3-flash-preview"
    llm_provider: str = "gemini"
    gemini_default_model: str = "gemini-3-flash-preview"
    openai_default_model: str = "gpt-4o-mini"
    openrouter_default_model: str = "openrouter/free"
    groq_default_model: str = "llama-3.3-70b-versatile"
    cloudflare_default_model: str = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"

    # Stage-specific LLM provider and model routing (blank inherits llm_provider / model_name)
    planner_llm_provider: str = ""
    planner_model_name: str = ""
    coder_llm_provider: str = ""
    coder_model_name: str = ""
    diagnosis_llm_provider: str = ""
    diagnosis_model_name: str = ""
    repair_llm_provider: str = ""
    repair_model_name: str = ""
    reviewer_llm_provider: str = ""
    reviewer_model_name: str = ""

    # Explicit secondary fallback provider (used only when explicitly configured and authorized)
    fallback_llm_provider: str = ""
    fallback_model_name: str = ""
    tertiary_llm_provider: str = ""
    tertiary_model_name: str = ""
    quaternary_llm_provider: str = ""
    quaternary_model_name: str = ""
    llm_allow_provider_fallback: bool = False
    llm_max_concurrent_requests: int = Field(default=3, ge=1, le=10)

    # SerpApi web research settings (kept strictly separate from LLM inference)
    serpapi_max_searches_per_run: int = Field(default=10, ge=0, le=50)
    serpapi_daily_budget: int = Field(default=50, ge=0, le=1000)
    serpapi_timeout_seconds: int = Field(default=10, ge=2, le=30)
    serpapi_max_results: int = Field(default=5, ge=1, le=10)
    serpapi_max_concurrent: int = Field(default=2, ge=1, le=5)
    # OpenRouter accepts only one of reasoning.effort and reasoning.max_tokens.
    # "effort" is the default and does not send a reasoning token cap.
    # "max_tokens" is the explicit alternative and does not send effort.
    openrouter_reasoning_mode: Literal["effort", "max_tokens"] = "effort"
    openrouter_reasoning_effort: Literal["none", "minimal", "low", "medium", "high"] = "low"
    openrouter_reasoning_max_tokens: int = Field(default=256, ge=1, le=8192)
    # Comma-separated model names that use reasoning.max_tokens instead of effort.
    openrouter_reasoning_max_tokens_models: str = ""
    # Used only after a definitive free-model quota error, and only when the
    # OpenRouter catalog shows this id is an available free chat model.
    openrouter_fallback_free_model: str = ""
    # Comma-separated OpenRouter model ids known to accept response_format json_object.
    # Other OpenRouter models are asked for a strict JSON object without that mode.
    openrouter_json_object_models: str = ""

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
    max_syntax_repairs: int = Field(default=2, ge=0, le=5)
    # OpenRouter reasoning tokens are counted inside this completion budget.
    # 4096 leaves room for a compact plan after a short reasoning trace.
    planner_max_output_tokens: int = Field(default=4096, ge=256, le=8192)
    planner_max_retries: int = Field(default=1, ge=0, le=3)
    # Coder budgets are separate from the planner and from the reviewer fallback.
    coder_manifest_max_output_tokens: int = Field(default=2048, ge=256, le=4096)
    coder_file_max_output_tokens: int = Field(default=4096, ge=256, le=8192)
    coder_file_max_retries: int = Field(default=1, ge=0, le=3)
    coder_max_project_attempts: int = Field(default=1, ge=1, le=3)
    coder_max_workers: int = Field(default=3, ge=1, le=8)
    coder_task_timeout_seconds: int = Field(default=180, ge=5, le=300)
    coder_batch_timeout_seconds: int = Field(default=360, ge=10, le=600)
    coder_checkpoint_reserve_seconds: int = Field(default=5, ge=1, le=60)
    pytest_timeout: int = Field(default=45, ge=5, le=300)
    # Bounds for provider calls and workflow stages. A timed-out stage must
    # leave a terminal or recoverable status instead of RUNNING forever.
    llm_request_timeout: int = Field(default=90, ge=5, le=600)
    agent_stage_timeout: int = Field(default=240, ge=15, le=1800)
    workflow_timeout: int = Field(default=900, ge=60, le=7200)
    stale_run_seconds: int = Field(default=45, ge=10, le=600)
    request_rate_limit: str = "300/minute"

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
        "groq_api_key",
        "cloudflare_account_id",
        "cloudflare_api_token",
        "serpapi_api_key",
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

    def provider_key_present(self, provider_name: str) -> bool:
        p = (provider_name or "").strip().lower()
        if p == "openai":
            # Strict credit protection: OpenAI is strictly forbidden and never marked present
            return False
        if p == "gemini":
            return bool(self.gemini_api_key.strip())
        if p == "openrouter":
            return bool(self.openrouter_api_key.strip())
        if p == "groq":
            return bool(self.groq_api_key.strip())
        if p in {"cloudflare", "workers_ai", "workers-ai"}:
            return bool(self.cloudflare_api_token.strip() and self.cloudflare_account_id.strip())
        return False

    @property
    def serpapi_configured(self) -> bool:
        return bool(self.serpapi_api_key.strip())

    @property
    def provider_ready(self) -> bool:
        """True when the selected provider (or an explicitly configured stage/fallback provider) has an API key."""
        candidates = (
            self.llm_provider,
            self.planner_llm_provider,
            self.coder_llm_provider,
            self.diagnosis_llm_provider,
            self.repair_llm_provider,
            self.reviewer_llm_provider,
        )
        for cand in candidates:
            prov = str(cand or "").strip().lower()
            if prov and self.provider_key_present(prov):
                return True
        if self.llm_allow_provider_fallback:
            for cand in (
                self.fallback_llm_provider,
                self.tertiary_llm_provider,
                self.quaternary_llm_provider,
            ):
                if cand and self.provider_key_present(cand):
                    return True
        return False

    @property
    def llm_configured(self) -> bool:
        return self.provider_ready


def listening_backend_port(configured: int | None = None) -> int:
    """Return the port this process was started with.

    ``uvicorn --port`` is the process's real bind port. ``BACKEND_PORT`` is the
    configured value. Health must report the port that is actually listening.
    """
    fallback = int(configured if configured is not None else get_settings().backend_port)
    argv = sys.argv
    if "--port" in argv:
        index = argv.index("--port")
        if index + 1 < len(argv):
            try:
                return int(argv[index + 1])
            except ValueError:
                return fallback
    return fallback


_SETTINGS_WATCH_ENV_KEYS = (
    "APP_ENV",
    "AEGIS_ENV_FILE",
    "LLM_PROVIDER",
    "MODEL_NAME",
    "GEMINI_DEFAULT_MODEL",
    "OPENAI_DEFAULT_MODEL",
    "OPENROUTER_DEFAULT_MODEL",
    "GROQ_DEFAULT_MODEL",
    "CLOUDFLARE_DEFAULT_MODEL",
    "PLANNER_LLM_PROVIDER",
    "PLANNER_MODEL_NAME",
    "CODER_LLM_PROVIDER",
    "CODER_MODEL_NAME",
    "DIAGNOSIS_LLM_PROVIDER",
    "DIAGNOSIS_MODEL_NAME",
    "REPAIR_LLM_PROVIDER",
    "REPAIR_MODEL_NAME",
    "REVIEWER_LLM_PROVIDER",
    "REVIEWER_MODEL_NAME",
    "FALLBACK_LLM_PROVIDER",
    "FALLBACK_MODEL_NAME",
    "TERTIARY_LLM_PROVIDER",
    "TERTIARY_MODEL_NAME",
    "QUATERNARY_LLM_PROVIDER",
    "QUATERNARY_MODEL_NAME",
    "LLM_ALLOW_PROVIDER_FALLBACK",
    "OPENROUTER_FALLBACK_FREE_MODEL",
    "OPENROUTER_REASONING_MODE",
    "OPENROUTER_REASONING_EFFORT",
    "OPENROUTER_REASONING_MAX_TOKENS",
    "OPENROUTER_REASONING_MAX_TOKENS_MODELS",
    "OPENROUTER_JSON_OBJECT_MODELS",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "OPENROUTER_API_KEY",
    "GROQ_API_KEY",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_API_TOKEN",
    "SERPAPI_API_KEY",
    "SERPAPI_MAX_SEARCHES_PER_RUN",
    "SERPAPI_DAILY_BUDGET",
    "SERPAPI_TIMEOUT_SECONDS",
    "SERPAPI_MAX_RESULTS",
    "SERPAPI_MAX_CONCURRENT",
    "DATABASE_URL",
    "CHROMA_PATH",
    "GENERATED_PROJECTS_PATH",
    "AUTH_REQUIRED",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "SESSION_SECRET",
)

_settings_lock = threading.Lock()
_cached_settings: Settings | None = None
_cached_fingerprint: tuple[Any, ...] | None = None


def _active_env_file_path() -> Path:
    custom = os.environ.get("AEGIS_ENV_FILE", "").strip()
    if custom:
        return Path(custom)
    return ROOT / ".env"


def _compute_settings_fingerprint(env_path: Path) -> tuple[Any, ...]:
    try:
        st = env_path.stat()
        file_sig: tuple[Any, ...] = (str(env_path), st.st_mtime_ns, st.st_size)
    except OSError:
        file_sig = (str(env_path), 0, 0)
    env_sig = tuple((k, os.environ.get(k)) for k in _SETTINGS_WATCH_ENV_KEYS)
    return (file_sig, env_sig)


def _clear_settings_cache() -> None:
    global _cached_settings, _cached_fingerprint
    with _settings_lock:
        _cached_settings = None
        _cached_fingerprint = None


def get_settings() -> Settings:
    """Return current Settings, automatically refreshing when .env on disk or watched env vars change."""
    global _cached_settings, _cached_fingerprint
    env_path = _active_env_file_path()
    fp = _compute_settings_fingerprint(env_path)
    with _settings_lock:
        if _cached_settings is not None and _cached_fingerprint == fp:
            return _cached_settings
        previous = _cached_settings
        loaded = Settings(_env_file=str(env_path))
        _cached_settings = loaded
        _cached_fingerprint = fp
        if previous is not None and (
            previous.llm_provider != loaded.llm_provider
            or previous.model_name != loaded.model_name
            or previous.planner_llm_provider != loaded.planner_llm_provider
            or previous.planner_model_name != loaded.planner_model_name
            or previous.coder_llm_provider != loaded.coder_llm_provider
            or previous.coder_model_name != loaded.coder_model_name
        ):
            logger.info(
                "settings reloaded from .env: llm_provider=%s model_name=%s planner_provider=%s planner_model=%s coder_provider=%s coder_model=%s",
                loaded.llm_provider,
                loaded.model_name,
                loaded.planner_llm_provider or loaded.llm_provider,
                loaded.planner_model_name or loaded.model_name,
                loaded.coder_llm_provider or loaded.llm_provider,
                loaded.coder_model_name or loaded.model_name,
            )
        return loaded


get_settings.cache_clear = _clear_settings_cache  # type: ignore[attr-defined]
