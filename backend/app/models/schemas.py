from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

AgentName = Literal["planner", "coder", "tester", "reviewer", "system", "evaluation", "memory"]
RunStatus = Literal[
    "queued",
    "running",
    "awaiting_plan_approval",
    "evaluation_passed",
    "completed",
    "failed",
    "cancelled",
    "awaiting_feedback",
]
EvalStatus = Literal["PASS", "FAIL", "PENDING"]


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    requirements: str = Field(default="", max_length=8000)
    technology_preferences: str = Field(default="", max_length=2000)
    repository: str = Field(default="", max_length=500)
    evaluation_criteria: str = Field(default="", max_length=4000)
    max_iterations: int = Field(default=3, ge=1, le=10)
    user_request: str = Field(..., min_length=8, max_length=12000)

    @field_validator("name", "user_request")
    @classmethod
    def strip_text(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        return v


class ProjectOut(BaseModel):
    id: str
    name: str
    description: str
    requirements: str
    technology_preferences: str
    repository: str
    evaluation_criteria: str
    max_iterations: int
    created_at: datetime
    updated_at: datetime | None = None
    archived_at: datetime | None = None
    pinned: bool = False
    source_project_id: str = ""
    file_count: int = 0
    run_count: int = 0
    latest_run_id: str = ""
    latest_run_status: str = ""
    latest_run_phase: str = ""


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    requirements: str | None = Field(default=None, max_length=8000)
    technology_preferences: str | None = Field(default=None, max_length=2000)
    evaluation_criteria: str | None = Field(default=None, max_length=4000)
    pinned: bool | None = None


class ContinueProjectRequest(BaseModel):
    user_request: str = Field(..., min_length=8, max_length=12000)
    requirement_kind: str = Field(default="feature", max_length=40)

    @field_validator("user_request", "requirement_kind")
    @classmethod
    def strip_continue(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be empty")
        return v


class WorkflowRunRequest(BaseModel):
    project_id: str
    user_request: str | None = None
    max_iterations: int | None = Field(default=None, ge=1, le=10)


class WorkflowRunOut(BaseModel):
    id: str
    project_id: str
    session_id: str
    status: str
    phase: str = "RECEIVED"
    plan: dict[str, Any] | None = None
    plan_approved: bool = False
    demo_mode: bool
    demo_scenario: str = ""
    iteration_count: int
    max_iterations: int
    error_message: str = ""
    final_output: dict[str, Any] | None = None
    preview: dict[str, Any] | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    cancel_requested: bool = False
    current_operation: str = ""
    latest_diagnostic: str = ""
    last_progress_at: datetime | None = None
    last_heartbeat_at: datetime | None = None
    timeout_deadline: datetime | None = None
    updated_at: datetime | None = None
    stage_attempt: int = 0
    worker_generation: int = 0
    worker_active: bool = False


class PlanModifyRequest(BaseModel):
    instructions: str = Field(..., min_length=2, max_length=8000)


class PlanRejectRequest(BaseModel):
    reason: str = Field(default="", max_length=4000)


class AgentEventOut(BaseModel):
    id: int
    run_id: str
    session_id: str
    project_id: str
    agent: str
    event: str
    status: str
    iteration: int
    payload: dict[str, Any] | None = None
    timestamp: datetime


class EvaluationOut(BaseModel):
    id: int
    run_id: str
    iteration: int
    status: str
    score: float | None = None
    criteria: list[Any]
    failures: list[Any]
    feedback: list[Any]
    demo_simulated: bool
    created_at: datetime


class MemorySearchRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=2000)
    project_id: str | None = None
    session_id: str | None = None
    agent: str | None = None
    memory_type: str | None = None
    n_results: int = Field(default=8, ge=1, le=50)


class MemoryItemOut(BaseModel):
    id: str
    content: str
    metadata: dict[str, Any]
    relevance: float | None = None
    store: str


class PasswordAuthRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=8, max_length=200)
    name: str = Field(default="", max_length=200)

    @field_validator("email")
    @classmethod
    def email_ok(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Enter a valid email address")
        return v


class AssistantRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    project_id: str | None = None
    run_id: str | None = None


class AssistantResponse(BaseModel):
    reply: str
    sources: list[str] = Field(default_factory=list)


class PlanRequest(BaseModel):
    project_id: str
    user_request: str | None = None


class RuntimeProbeRequest(BaseModel):
    method: str = "GET"
    path: str = "/students"
    json_body: dict[str, Any] | None = None


class HealthOut(BaseModel):
    status: str
    llm_configured: bool
    llm_message: str
    version: str
    memory_storage_mode: str = "local"
    sqlite_connected: bool = True
    chroma_connected: bool = True
    google_oauth_configured: bool = False
    auth_required: bool = True
    isolation_mode: str = "RESTRICTED_LOCAL_MODE"
    backend_port: int = 18765
    llm_provider: str = ""
    llm_model: str = ""
    provider_ready: bool = False
    configured_provider: str = ""
    configured_model: str = ""
