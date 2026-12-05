from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker, Session

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UserAccount(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str] = mapped_column(String(256), default="")
    password_salt: Mapped[str] = mapped_column(String(64), default="")
    provider: Mapped[str] = mapped_column(String(40), default="password")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    requirements: Mapped[str] = mapped_column(Text, default="")
    technology_preferences: Mapped[str] = mapped_column(Text, default="")
    repository: Mapped[str] = mapped_column(String(500), default="")
    evaluation_criteria: Mapped[str] = mapped_column(Text, default="")
    max_iterations: Mapped[int] = mapped_column(Integer, default=3)
    owner_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    pinned: Mapped[bool] = mapped_column(default=False)
    source_project_id: Mapped[str] = mapped_column(String(36), default="")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    sessions: Mapped[list["DevSession"]] = relationship(back_populates="project")
    runs: Mapped[list["WorkflowRun"]] = relationship(back_populates="project")


class DevSession(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    user_request: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    project: Mapped[Project] = relationship(back_populates="sessions")
    events: Mapped[list["AgentEvent"]] = relationship(back_populates="session")


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), nullable=False)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="queued")
    phase: Mapped[str] = mapped_column(String(40), default="RECEIVED")
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    plan_approved: Mapped[bool] = mapped_column(default=False)
    graph_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    preview: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    demo_mode: Mapped[bool] = mapped_column(default=True)
    demo_scenario: Mapped[str] = mapped_column(String(40), default="")
    iteration_count: Mapped[int] = mapped_column(Integer, default=0)
    max_iterations: Mapped[int] = mapped_column(Integer, default=3)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    error_message: Mapped[str] = mapped_column(Text, default="")
    final_output: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    current_operation: Mapped[str] = mapped_column(String(400), default="")
    stage_attempt: Mapped[int] = mapped_column(Integer, default=0)
    latest_diagnostic: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_progress_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    timeout_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    worker_generation: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    project: Mapped[Project] = relationship(back_populates="runs")
    events: Mapped[list["AgentEvent"]] = relationship(back_populates="run")
    outputs: Mapped[list["AgentOutput"]] = relationship(back_populates="run")
    evaluations: Mapped[list["EvaluationResult"]] = relationship(back_populates="run")


class AgentEvent(Base):
    __tablename__ = "agent_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("workflow_runs.id"), nullable=False)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), nullable=False)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False)
    agent: Mapped[str] = mapped_column(String(40), default="system")
    event: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="")
    iteration: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped[WorkflowRun] = relationship(back_populates="events")
    session: Mapped[DevSession] = relationship(back_populates="events")


class AgentOutput(Base):
    __tablename__ = "agent_outputs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("workflow_runs.id"), nullable=False)
    agent: Mapped[str] = mapped_column(String(40), nullable=False)
    iteration: Mapped[int] = mapped_column(Integer, default=0)
    output: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped[WorkflowRun] = relationship(back_populates="outputs")


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("workflow_runs.id"), nullable=False)
    iteration: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    criteria: Mapped[list[Any]] = mapped_column(JSON, default=list)
    failures: Mapped[list[Any]] = mapped_column(JSON, default=list)
    feedback: Mapped[list[Any]] = mapped_column(JSON, default=list)
    demo_simulated: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped[WorkflowRun] = relationship(back_populates="evaluations")


class MemoryMetadata(Base):
    __tablename__ = "memory_metadata"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    session_id: Mapped[str] = mapped_column(String(36), default="")
    agent: Mapped[str] = mapped_column(String(40), default="")
    memory_type: Mapped[str] = mapped_column(String(40), default="general")
    store: Mapped[str] = mapped_column(String(20), default="chroma")
    summary: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


_engine = None
_SessionLocal = None


def get_engine():
    global _engine
    if _engine is None:
        settings = get_settings()
        settings.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{settings.sqlite_path}"
        _engine = create_engine(url, connect_args={"check_same_thread": False})
    return _engine


def get_session_factory():
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _SessionLocal


def reset_engine() -> None:
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None


def init_db() -> None:
    Base.metadata.create_all(get_engine())
    with get_engine().begin() as conn:
        cols = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(workflow_runs)")]
        alters = {
            "demo_scenario": "ALTER TABLE workflow_runs ADD COLUMN demo_scenario VARCHAR(40) DEFAULT ''",
            "phase": "ALTER TABLE workflow_runs ADD COLUMN phase VARCHAR(40) DEFAULT 'RECEIVED'",
            "plan": "ALTER TABLE workflow_runs ADD COLUMN plan JSON",
            "plan_approved": "ALTER TABLE workflow_runs ADD COLUMN plan_approved BOOLEAN DEFAULT 0",
            "graph_snapshot": "ALTER TABLE workflow_runs ADD COLUMN graph_snapshot JSON",
            "preview": "ALTER TABLE workflow_runs ADD COLUMN preview JSON",
            "current_operation": "ALTER TABLE workflow_runs ADD COLUMN current_operation VARCHAR(400) DEFAULT ''",
            "stage_attempt": "ALTER TABLE workflow_runs ADD COLUMN stage_attempt INTEGER DEFAULT 0",
            "latest_diagnostic": "ALTER TABLE workflow_runs ADD COLUMN latest_diagnostic TEXT DEFAULT ''",
            "updated_at": "ALTER TABLE workflow_runs ADD COLUMN updated_at DATETIME",
            "last_progress_at": "ALTER TABLE workflow_runs ADD COLUMN last_progress_at DATETIME",
            "last_heartbeat_at": "ALTER TABLE workflow_runs ADD COLUMN last_heartbeat_at DATETIME",
            "timeout_deadline": "ALTER TABLE workflow_runs ADD COLUMN timeout_deadline DATETIME",
            "worker_generation": "ALTER TABLE workflow_runs ADD COLUMN worker_generation INTEGER DEFAULT 0",
        }
        for name, sql in alters.items():
            if name not in cols:
                conn.exec_driver_sql(sql)
        project_cols = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(projects)")]
        project_alters = {
            "owner_id": "ALTER TABLE projects ADD COLUMN owner_id VARCHAR(36) DEFAULT ''",
            "pinned": "ALTER TABLE projects ADD COLUMN pinned BOOLEAN DEFAULT 0",
            "source_project_id": "ALTER TABLE projects ADD COLUMN source_project_id VARCHAR(36) DEFAULT ''",
            "archived_at": "ALTER TABLE projects ADD COLUMN archived_at DATETIME",
            "updated_at": "ALTER TABLE projects ADD COLUMN updated_at DATETIME",
        }
        for name, sql in project_alters.items():
            if name not in project_cols:
                conn.exec_driver_sql(sql)
    from app.auth.passwords import seed_demo_user

    seed_demo_user()


def get_db() -> Session:
    return get_session_factory()()
