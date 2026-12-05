from __future__ import annotations

import inspect
import json
import logging
import random
import re
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agents.base import BaseAgent
from app.agents.llm import (
    LLMCallError,
    PLANNER_RETRY_SYSTEM,
    PLANNER_SYSTEM,
    classify_llm_exception,
    get_llm,
    output_token_budget,
    parse_complete_json_object,
    resolve_agent_llm,
    resolve_stage_route,
    retry_delay_seconds,
)
from app.config import get_settings
from app.graph.scenarios import annotate_plan_with_memory
from app.logging_config import log_event

logger = logging.getLogger(__name__)


def _backoff_seconds(attempt: int) -> float:
    """Exponential delay with a little jitter. attempt is the failed attempt number."""
    base = min(4.0, 0.5 * (2 ** max(0, attempt - 1)))
    return base + random.uniform(0, 0.1)


def detect_project_type(request: str = "", plan: dict[str, Any] | list[Any] | None = None) -> str:
    """Classify the intended application archetype to avoid forcing a single stack."""
    req_lower = (request or "").lower()
    p = plan if isinstance(plan, dict) else {}
    files_list = plan if isinstance(plan, list) else (p.get("files") or [])
    obj_lower = str(p.get("project_goal") or p.get("project_objective") or "").lower()
    files = _file_items(files_list)
    combined = f"{req_lower} {obj_lower} {' '.join(files).lower()}"

    def _has_kw(keywords: tuple[str, ...]) -> bool:
        return any(re.search(r"\b" + re.escape(k) + r"\b", combined) for k in keywords)

    if _has_kw(("cli", "command line", "script", "terminal tool", "console tool", "argparse", "click")):
        return "cli_tool"
    if _has_kw(("data processing", "pipeline", "etl", "batch process", "csv processor", "data analysis")):
        return "data_processing"
    if _has_kw(("frontend only", "static site", "landing page", "react app only", "vue only", "html/css only")):
        return "frontend_only"
    if _has_kw(("backend only", "api only", "microservice", "headless", "no frontend", "rest api only", "rest api")):
        return "backend_service"
    if _has_kw(("dashboard", "portal", "fullstack", "full stack", "web app", "web application", "ui")):
        return "fullstack"
    return "fullstack" if any(f.endswith(".html") for f in files) else "backend_service"


def normalize_plan(plan: dict[str, Any], request: str = "") -> dict[str, Any]:
    goal = str(plan.get("project_goal") or "").strip()
    if not goal or goal.startswith("Implement the requested software:") or goal.startswith("{"):
        plan["project_goal"] = (request.split(".")[0][:240] if request else "Create the requested software.")
    plan["requirements"] = list(plan.get("requirements") or [])

    # Project Archetype Adaptation
    project_type = plan.get("project_type") or detect_project_type(request, plan)
    plan["project_type"] = project_type

    if project_type == "cli_tool":
        plan["frontend"] = {"pages": [], "components": [], "ui_approach": "None (CLI Tool)"}
        plan["backend"] = {"framework": "CLI/Script", "services": [], "database": "None unless required"}
        plan["database"] = {"type": "None", "models": []}
        plan["startup_command"] = plan.get("startup_command") or "python -m src.cli --help"
        plan["health_check"] = plan.get("health_check") or {"type": "exit_code", "command": "python -m src.cli --help"}
    elif project_type == "data_processing":
        plan["frontend"] = {"pages": [], "components": [], "ui_approach": "None (Data Processing Pipeline)"}
        plan["backend"] = {"framework": "Data Pipeline", "services": [], "database": "File/Database"}
        plan["database"] = {"type": "File/SQLite", "models": []}
        plan["startup_command"] = plan.get("startup_command") or "python -m src.pipeline"
        plan["health_check"] = plan.get("health_check") or {"type": "exit_code", "command": "python -m src.pipeline --test"}
    elif project_type == "frontend_only":
        plan["frontend"] = plan.get("frontend") or {"pages": ["index.html"], "components": [], "ui_approach": "Responsive Web Interface"}
        plan["backend"] = {"framework": "Static", "services": [], "database": "None"}
        plan["database"] = {"type": "None", "models": []}
        plan["startup_command"] = plan.get("startup_command") or "static"
        plan["health_check"] = plan.get("health_check") or {"type": "http", "path": "/"}
    elif project_type == "backend_service":
        plan["frontend"] = {"pages": [], "components": [], "ui_approach": "None (Backend Service / API)"}
        plan["backend"] = plan.get("backend") or {"framework": "FastAPI", "services": [], "database": "SQLite-compatible"}
        plan["database"] = plan.get("database") or {"type": "SQLite-compatible", "models": []}
        plan["startup_command"] = plan.get("startup_command") or "uvicorn app.main:app"
        plan["health_check"] = plan.get("health_check") or {"type": "http", "path": "/health"}
    else:  # fullstack
        plan["frontend"] = plan.get("frontend") or {"pages": ["index.html"], "components": [], "ui_approach": "Integrated Web UI"}
        plan["backend"] = plan.get("backend") or {"framework": "FastAPI", "services": [], "database": "SQLite-compatible"}
        plan["database"] = plan.get("database") or {"type": "SQLite-compatible", "models": []}
        plan["startup_command"] = plan.get("startup_command") or "uvicorn app.main:app"
        plan["health_check"] = plan.get("health_check") or {"type": "http", "path": "/"}

    plan["apis"] = list(plan.get("apis") or [])
    plan["files"] = list(plan.get("files") or [])
    plan["tasks"] = list(plan.get("tasks") or [])
    plan["testing"] = list(plan.get("testing") or [])
    plan["evaluation"] = list(plan.get("evaluation") or [])
    plan["assumptions"] = list(plan.get("assumptions") or [])
    plan["dependencies"] = list(plan.get("dependencies") or [])
    plan["risks"] = list(plan.get("risks") or plan.get("potential_risks") or [])
    plan["technical_notes"] = list(plan.get("technical_notes") or [])
    plan["expected_output"] = plan.get("expected_output") or "Working software with tests"
    return plan


class PlannerSchema(BaseModel):
    """Concise planner contract. Legacy demo keys are still accepted."""

    model_config = ConfigDict(extra="allow")

    project_objective: str = ""
    project_goal: str = ""
    requirements_summary: list[str] | str = Field(default_factory=list)
    requirements: list[str] | str = Field(default_factory=list)
    implementation_steps: list[Any] = Field(default_factory=list)
    tasks: list[Any] = Field(default_factory=list)
    files: list[Any] = Field(default_factory=list)
    dependencies: list[Any] = Field(default_factory=list)
    test_strategy: list[Any] | str = Field(default_factory=list)
    testing: list[Any] | str = Field(default_factory=list)
    acceptance_criteria: list[Any] | str = Field(default_factory=list)
    evaluation: list[Any] | str = Field(default_factory=list)
    risks: list[Any] = Field(default_factory=list)

    def objective(self) -> str:
        return str(self.project_objective or self.project_goal).strip()

    def requirement_items(self) -> list[str]:
        return _text_items(self.requirements_summary or self.requirements)

    def step_items(self) -> list[Any]:
        return list(self.implementation_steps or self.tasks)

    def test_items(self) -> list[str]:
        return _text_items(self.test_strategy or self.testing)

    def acceptance_items(self) -> list[str]:
        return _text_items(self.acceptance_criteria or self.evaluation)

    def problems(self) -> list[str]:
        missing: list[str] = []
        objective = self.objective()
        if not objective or objective.startswith("{"):
            missing.append("project objective")
        if not self.requirement_items():
            missing.append("requirements summary")
        if not self.step_items():
            missing.append("implementation steps")
        if not _file_items(self.files):
            missing.append("files")
        if not self.test_items():
            missing.append("test strategy")
        if not self.acceptance_items():
            missing.append("acceptance criteria")
        return missing

    def to_workflow_plan(self, raw: dict[str, Any]) -> dict[str, Any]:
        plan = dict(raw)
        plan["project_goal"] = self.objective()
        if not plan.get("requirements"):
            plan["requirements"] = self.requirement_items()
        if not plan.get("tasks"):
            steps = self.step_items()
            tasks = []
            for index, step in enumerate(steps, 1):
                prev_id = f"T{index-1}" if index > 1 else None
                step_str = str(step)
                # Assign role and depends_on
                step_lower = step_str.lower()
                role = "database" if any(re.search(r"\b" + re.escape(w) + r"\b", step_lower) for w in ("model", "db", "schema", "database", "table")) else \
                       "frontend" if any(re.search(r"\b" + re.escape(w) + r"\b", step_lower) for w in ("ui", "page", "html", "css", "component", "frontend")) else \
                       "test" if any(re.search(r"\b" + re.escape(w) + r"\b", step_lower) for w in ("test", "verify", "spec", "assert")) else "coder"
                tasks.append(
                    step if isinstance(step, dict) else {
                        "id": f"T{index}",
                        "title": step_str[:80],
                        "description": step_str,
                        "owner": role,
                        "depends_on": [prev_id] if prev_id else [],
                        "required": True,
                    }
                )
            plan["tasks"] = tasks
        if not plan.get("files"):
            plan["files"] = _file_items(self.files)
        if not plan.get("dependencies"):
            plan["dependencies"] = [str(item) for item in self.dependencies]
        if not plan.get("testing"):
            plan["testing"] = self.test_items()
        if not plan.get("evaluation"):
            plan["evaluation"] = self.acceptance_items()
        if not plan.get("risks"):
            plan["risks"] = [str(item) for item in self.risks]
        return plan


def plan_is_complete(plan: dict[str, Any]) -> bool:
    return (
        bool(str(plan.get("project_goal") or "").strip())
        and isinstance(plan.get("files"), list)
        and bool(plan.get("files"))
        and isinstance(plan.get("tasks"), list)
        and bool(plan.get("tasks"))
        and not plan.get("parse_error")
    )


def _text_items(value: Any) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _file_items(value: Any) -> list[str]:
    paths: list[str] = []
    if not isinstance(value, list):
        return paths
    for item in value:
        if isinstance(item, str) and item.strip():
            paths.append(item.strip())
        elif isinstance(item, dict) and str(item.get("path") or "").strip():
            paths.append(str(item["path"]).strip())
    return paths


def _attempt_limit(context: dict[str, Any]) -> int:
    raw = context.get("planner_max_retries")
    if raw is None:
        raw = get_settings().planner_max_retries
    try:
        retries = int(raw)
    except (TypeError, ValueError):
        retries = 1
    return 1 + max(0, min(retries, 3))


def _planner_budget(context: dict[str, Any]) -> int:
    raw = context.get("planner_max_output_tokens")
    if raw is None:
        raw = get_settings().planner_max_output_tokens
    try:
        requested = int(raw)
    except (TypeError, ValueError):
        requested = 4096
    return output_token_budget(requested, fallback=4096)


def _compact_memory(memory: dict[str, Any]) -> dict[str, Any]:
    episodic = []
    for item in (memory.get("episodic") or [])[:2]:
        episodic.append(str(item)[:160])
    semantic = []
    for item in (memory.get("semantic") or [])[:2]:
        if isinstance(item, dict):
            semantic.append(str(item.get("content") or "")[:160])
        else:
            semantic.append(str(item)[:160])
    errors = [str(item)[:160] for item in (memory.get("errors") or [])[:1]]
    return {"episodic": episodic, "semantic": semantic, "errors": errors}


def _feedback_text(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("user_modifications") or value.get("summary") or "")
    return str(value or "")


def _planner_user_payload(context: dict[str, Any], memory: dict[str, Any], *, shorten: bool) -> str:
    request = str(context.get("user_request") or "")[:1200]
    if shorten:
        body = {
            "project_name": str(context.get("project_name") or "")[:200],
            "user_request": request,
            "description": str(context.get("description") or "")[:300],
            "requirements": str(context.get("requirements") or "")[:400],
            "technology_preferences": str(context.get("technology_preferences") or "")[:200],
            "evaluation_criteria": str(context.get("evaluation_criteria") or "")[:200],
            "max_iterations": context.get("max_iterations") or "",
            "instruction": (
                "The previous plan used the entire output budget and was discarded. "
                "Return a shorter complete JSON plan with at most 2 items in each list."
            ),
        }
        return json.dumps(body, default=str)[:1800]
    body = {
        "project_name": str(context.get("project_name") or "")[:200],
        "description": str(context.get("description") or "")[:600],
        "user_request": request,
        "requirements": str(context.get("requirements") or "")[:800],
        "technology_preferences": str(context.get("technology_preferences") or "")[:300],
        "evaluation_criteria": str(context.get("evaluation_criteria") or "")[:300],
        "max_iterations": context.get("max_iterations") or "",
        "retrieved_memory": _compact_memory(memory),
        "feedback": _feedback_text(context.get("feedback"))[:400],
    }
    return json.dumps(body, default=str)[:3500]


def _planner_reasoning_body(provider: str) -> dict[str, Any] | None:
    """One OpenRouter control. minimal keeps reasoning out of the plan budget."""
    if provider != "openrouter":
        return None
    return {"reasoning_mode": "effort", "reasoning": {"effort": "minimal"}}


def _complete_plan(llm: Any, system: str, user: str, budget: int, extra: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    kwargs: dict[str, Any] = {"max_output_tokens": budget}
    parameters = inspect.signature(llm.complete).parameters
    accepts_extra = "request_extra_body" in parameters or any(
        item.kind is inspect.Parameter.VAR_KEYWORD for item in parameters.values()
    )
    if extra is not None and accepts_extra:
        kwargs["request_extra_body"] = extra
    return llm.complete(system, user, **kwargs)


def _give_up(kind: str, message: str, usage: dict[str, Any], attempt: int, allowed: int) -> None:
    raise LLMCallError(
        kind,
        f"{message} Planner attempts used: {attempt} of {allowed}.",
        usage=usage,
        retryable=False,
    )


class PlannerAgent(BaseAgent):
    name = "planner"

    def run(self, context: dict[str, Any]) -> dict[str, Any]:
        request = context.get("user_request", "")
        project_id = context.get("project_id", "")
        session_id = context.get("session_id", "")
        try:
            memory = self.relevant_memory(project_id, request, session_id)
        except Exception as exc:  # noqa: BLE001
            memory = {"episodic": [], "semantic": [], "errors": [str(exc)]}
        llm = resolve_agent_llm(get_llm, "planner")
        route = resolve_stage_route("planner")
        selected_model = str(getattr(llm, "model_name", "") or route["primary_model"] or get_settings().model_name)
        log_event(
            logger,
            "planner.provider_selected",
            run_id=context.get("run_id"),
            project_id=project_id,
            agent="planner",
            stage="planner",
            selected_provider=llm.name,
            selected_model=selected_model,
            stage_override_active=route["stage_override_active"],
            fallback_provider=route["fallback_provider"],
            fallback_model=route["fallback_model"],
            fallback_authorized=route["fallback_authorized"],
            fallback_configured=route["fallback_configured"],
        )
        budget = _planner_budget(context)
        allowed = _attempt_limit(context)
        seen: set[str] = set()
        last_error: LLMCallError | None = None
        for attempt in range(1, allowed + 1):
            system = PLANNER_SYSTEM if attempt == 1 else PLANNER_RETRY_SYSTEM
            user = _planner_user_payload(context, memory, shorten=attempt > 1)
            extra = _planner_reasoning_body(llm.name)
            try:
                raw, usage = _complete_plan(llm, system, user, budget, extra)
            except Exception as exc:
                classified = exc if isinstance(exc, LLMCallError) else classify_llm_exception(exc)
                if classified is None:
                    raise
                last_error = classified
                will_retry = bool(classified.retryable and attempt < allowed)
                err_provider = str(classified.usage.get("provider") or llm.name)
                err_model = str(classified.usage.get("model") or getattr(llm, "model_name", "") or selected_model)
                usage = {
                    **classified.usage,
                    "provider": err_provider,
                    "model": err_model,
                    "stage": "planner",
                    "attempt": attempt,
                    "output_budget": budget,
                    "transient": bool(classified.usage.get("transient", classified.retryable)),
                    "retry_attempted": will_retry,
                }
                log_event(
                    logger,
                    "planner.llm_call",
                    run_id=context.get("run_id"),
                    project_id=project_id,
                    agent="planner",
                    status="FAILED",
                    stage="planner",
                    provider=err_provider,
                    model=err_model,
                    attempt=attempt,
                    exception_type=usage.get("exception_type") or type(exc).__name__,
                    cause_type=usage.get("cause_type") or "",
                    safe_message=usage.get("safe_message") or str(classified),
                    http_status=usage.get("http_status"),
                    transient=usage["transient"],
                    retry_attempted=will_retry,
                    connection_detail=usage.get("connection_detail") or "",
                )
                if not will_retry:
                    _give_up(classified.kind, str(classified), usage, attempt, allowed)
                if classified.kind in {"connection", "provider", "rate_limit"}:
                    delay = retry_delay_seconds(classified, attempt)
                    if delay > 0:
                        time.sleep(delay)
                continue
            signature = (raw or "").strip()
            if signature in seen:
                _give_up(
                    "invalid_json",
                    "Planner repeated an unusable response.",
                    usage,
                    attempt,
                    allowed,
                )
            seen.add(signature)
            if not signature:
                last_error = LLMCallError(
                    "empty",
                    "The model returned an empty response.",
                    usage=usage,
                    retryable=True,
                )
                if attempt >= allowed:
                    _give_up("empty", str(last_error), usage, attempt, allowed)
                continue
            try:
                parsed = parse_complete_json_object(raw)
                schema = PlannerSchema.model_validate(parsed)
            except (ValueError, ValidationError) as exc:
                last_error = LLMCallError(
                    "invalid_json",
                    "Planner response was not complete JSON.",
                    usage=usage,
                    retryable=True,
                )
                if attempt >= allowed:
                    _give_up("invalid_json", f"{last_error} {exc}", usage, attempt, allowed)
                continue
            problems = schema.problems()
            if problems:
                last_error = LLMCallError(
                    "invalid_plan",
                    "Planner response is missing required fields: " + ", ".join(problems),
                    usage=usage,
                    retryable=True,
                )
                if attempt >= allowed:
                    _give_up(last_error.kind, str(last_error), usage, attempt, allowed)
                continue
            plan = normalize_plan(schema.to_workflow_plan(parsed), request)
            plan["agent"] = self.name
            used_provider = str(usage.get("provider") or llm.name)
            used_model = str(usage.get("model") or getattr(llm, "model_name", "") or selected_model)
            plan["usage"] = {
                **usage,
                "provider": used_provider,
                "model": used_model,
                "planner_attempts": attempt,
                "max_output_tokens": budget,
            }
            plan["llm_provider"] = used_provider
            plan["llm_model"] = used_model
            plan = annotate_plan_with_memory(plan, memory)
            plan["creation_tasks"] = plan.get("creation_tasks") or []
            if any(k in request.lower() for k in ("hero image", "generate an image", "logo")):
                if not plan["creation_tasks"]:
                    plan["creation_tasks"] = [{"type": "image", "prompt": request[:400]}]
            from app.creation.providers import run_creation_tasks

            if plan["creation_tasks"]:
                plan["creation_results"] = run_creation_tasks(plan["creation_tasks"])
            self.memory.store_memory(
                f"Plan: {plan.get('project_goal')}. Tasks: {plan.get('tasks')}",
                project_id=project_id,
                session_id=session_id,
                agent=self.name,
                memory_type="plan",
            )
            return plan
        if last_error:
            _give_up(last_error.kind, str(last_error), last_error.usage, allowed, allowed)
        raise LLMCallError("provider", "Planner did not return a plan.", retryable=False)
