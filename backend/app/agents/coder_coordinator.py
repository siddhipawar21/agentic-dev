"""Parallel, dependency-aware Coding Task Orchestrator for the Aegis Forge Coder stage."""

from __future__ import annotations

import ast
import concurrent.futures
import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.agents.llm import (
    CODER_FILE_CONTINUE_SYSTEM,
    CODER_FILE_RETRY_SYSTEM,
    CODER_FILE_SYSTEM,
    CODER_REPAIR_SYSTEM,
    LLMCallError,
)
from app.config import get_settings
from app.services.workspace import workspace_service
from app.services.file_validation import repair_python_syntax_deterministically, validate_file_content

STATE_FILENAME = ".aegis_coder_state.json"

WORKER_DEFINITIONS: dict[str, dict[str, str]] = {
    "backend_foundation": {
        "worker_id": "worker-1-foundation",
        "title": "Worker 1 — Backend Foundation",
        "role": "backend_foundation",
        "instruction": (
            "Role: Backend Foundation Worker. Generate foundational models, schemas, database setup, "
            "configuration, or shared utilities with stable class/function signatures and zero circular imports."
        ),
    },
    "business_logic": {
        "worker_id": "worker-2-logic",
        "title": "Worker 2 — Business Logic",
        "role": "business_logic",
        "instruction": (
            "Role: Business Logic Worker. Implement domain services, scoring, validation rules, and resource "
            "allocation strictly consuming the provided foundation contracts in `interfaces`."
        ),
    },
    "api_integration": {
        "worker_id": "worker-3-api",
        "title": "Worker 3 — API and Integration",
        "role": "api_integration",
        "instruction": (
            "Role: API & Integration Worker. Wire routes, request/response handlers, and application entrypoints "
            "using only the exact symbols exported in `interfaces`."
        ),
    },
    "test_verification": {
        "worker_id": "worker-4-tests",
        "title": "Worker 4 — Test and Verification",
        "role": "test_verification",
        "instruction": (
            "Role: Test & Verification Worker. Write deterministic, isolated pytest tests exercising the exported "
            "contracts in `interfaces` without mutating shared global state."
        ),
    },
    "documentation": {
        "worker_id": "worker-5-docs",
        "title": "Worker 5 — Documentation & Config",
        "role": "documentation",
        "instruction": (
            "Role: Documentation & Config Worker. Write concise documentation or configuration matching the "
            "implemented modules and entrypoints."
        ),
    },
    "frontend_ui": {
        "worker_id": "worker-6-frontend",
        "title": "Worker 6 — Frontend & UI",
        "role": "frontend_ui",
        "instruction": (
            "Role: Frontend & UI Worker. Build responsive, user-facing HTML/JS/CSS frontend pages and dashboards "
            "that consume the backend API endpoints, displaying live statistics, interactive forms, and clear loading/error states."
        ),
    },
}

_FOUNDATION_STEMS = {
    "models",
    "model",
    "schemas",
    "schema",
    "db",
    "database",
    "config",
    "settings",
    "utils",
    "util",
    "helpers",
    "helper",
    "types",
    "constants",
    "exceptions",
    "errors",
    "base",
    "__init__",
}

_API_STEMS = {
    "main",
    "app",
    "server",
    "api",
    "routes",
    "route",
    "router",
    "routers",
    "views",
    "endpoints",
    "cli",
    "wsgi",
    "asgi",
}


def classify_worker_role(path: str, purpose: str = "") -> str:
    """Assign a task-oriented specialized worker role for a planned file."""
    norm = path.replace("\\", "/").strip("/").lower()
    name = norm.rsplit("/", 1)[-1]
    stem = name.rsplit(".", 1)[0]
    parts = norm.split("/")

    if (
        name.startswith("test_")
        or name.endswith("_test.py")
        or stem == "conftest"
        or "tests" in parts
    ):
        return "test_verification"

    if norm.endswith((".html", ".css", ".js", ".jsx", ".ts", ".tsx")) or any(part in {"static", "frontend", "templates", "ui", "public"} for part in parts):
        return "frontend_ui"

    if not norm.endswith(".py"):
        return "documentation"

    if stem in _FOUNDATION_STEMS or any(part in {"models", "schemas", "db", "core", "common", "utils"} for part in parts[:-1]):
        return "backend_foundation"

    if stem in _API_STEMS or any(part in {"api", "routes", "routers", "endpoints"} for part in parts[:-1]):
        # Note: if a small 2-file project only has src/models.py and src/app.py, src/app.py is api_integration
        return "api_integration"

    purpose_lower = (purpose or "").lower()
    if any(tok in purpose_lower for tok in ("schema", "data model", "database config", "shared utility")):
        return "backend_foundation"
    if any(tok in purpose_lower for tok in ("fastapi", "endpoint", "route", "http", "cli entrypoint")):
        return "api_integration"
    return "business_logic"


def infer_plan_dependencies(paths: list[str]) -> dict[str, list[str]]:
    """Deterministically infer safe dependency edges across planned files when not explicitly specified."""
    unique: list[str] = []
    for p in paths:
        if p and p not in unique:
            unique.append(p)

    roles = {p: classify_worker_role(p) for p in unique}
    foundation = [p for p in unique if roles[p] == "backend_foundation" and not p.endswith("__init__.py")]
    init_files = [p for p in unique if p.endswith("__init__.py")]
    logic = [p for p in unique if roles[p] == "business_logic"]
    api = [p for p in unique if roles[p] == "api_integration"]
    frontend = [p for p in unique if roles[p] == "frontend_ui"]
    tests = [p for p in unique if roles[p] == "test_verification"]
    docs = [p for p in unique if roles[p] == "documentation"]

    deps: dict[str, list[str]] = {p: [] for p in unique}

    # Within foundation: if models.py and schemas.py both exist, schemas depends on models;
    # otherwise foundation modules are independent and can run concurrently.
    models_files = [p for p in foundation if p.rsplit("/", 1)[-1].startswith("model")]
    for p in foundation:
        stem = p.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
        if stem.startswith("schema") and models_files:
            deps[p] = [m for m in models_files if m != p]
        elif init_files:
            pkg = p.rsplit("/", 1)[0] if "/" in p else ""
            deps[p] = [i for i in init_files if (i.rsplit("/", 1)[0] if "/" in i else "") == pkg and i != p]

    # Business logic modules depend on foundation modules, NOT on each other -> run in parallel!
    for p in logic:
        deps[p] = list(foundation)

    # API / Integration modules depend on foundation + business logic modules
    for p in api:
        deps[p] = list(dict.fromkeys(foundation + logic))

    # Frontend UI modules depend on API integration and foundation
    for p in frontend:
        deps[p] = list(dict.fromkeys(foundation + logic + api))

    # Tests: unit tests for a specific module depend on that module + foundation;
    # general API/app tests depend on API + logic + foundation.
    code_by_stem = {
        p.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower(): p
        for p in (foundation + logic + api)
    }
    for p in tests:
        stem = p.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
        target_stem = ""
        if stem.startswith("test_"):
            target_stem = stem[len("test_") :]
        elif stem.endswith("_test"):
            target_stem = stem[: -len("_test")]
        if target_stem and target_stem in code_by_stem and target_stem not in _API_STEMS:
            matched = code_by_stem[target_stem]
            deps[p] = list(dict.fromkeys(deps.get(matched, []) + [matched]))
        else:
            deps[p] = list(dict.fromkeys(foundation + logic + api))

    # Docs depend on foundation/api if present
    for p in docs:
        deps[p] = list(dict.fromkeys(foundation + api))[:2]

    return deps


def build_raw_manifest_from_plan(plan: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    """Build a deterministic manifest payload from the approved plan without an extra LLM call."""
    planned_paths: list[str] = list(brief.get("planned_files") or [])
    task_descriptions: dict[str, str] = {}
    if isinstance(plan.get("tasks"), list):
        for item in plan["tasks"]:
            if isinstance(item, dict):
                f_path = str(item.get("file") or item.get("path") or "").strip()
                desc = str(item.get("description") or item.get("title") or "").strip()
                if f_path and desc:
                    task_descriptions[f_path] = desc[:140]
    if isinstance(plan.get("files"), list):
        for item in plan["files"]:
            if isinstance(item, dict):
                f_path = str(item.get("path") or "").strip()
                desc = str(item.get("purpose") or item.get("description") or "").strip()
                if f_path and desc:
                    task_descriptions[f_path] = desc[:140]

    inferred_deps = infer_plan_dependencies(planned_paths)
    files_list: list[dict[str, Any]] = []
    for path in planned_paths:
        role = classify_worker_role(path)
        default_purpose = (
            f"Implement {role.replace('_', ' ')} module {path}"
            if path.endswith(".py")
            else f"Provide project documentation in {path}"
        )
        files_list.append(
            {
                "path": path,
                "purpose": task_descriptions.get(path) or default_purpose,
                "depends_on": inferred_deps.get(path, []),
                "syntax_validation": path.endswith(".py"),
                "required": not path.lower().endswith("readme.md"),
            }
        )
    return {"files": files_list}


def sha256_text(content: str) -> str:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8", errors="replace")).hexdigest()


@dataclass
class TaskCommitGuard:
    """Prevents timed-out or cancelled background workers from committing late outputs."""

    task_id: str
    path: str
    deadline_monotonic: float
    _lock: threading.Lock = field(default_factory=threading.Lock)
    expired: bool = False
    committed: bool = False
    cancel_reason: str = ""

    def mark_expired(self, reason: str = "task_deadline") -> None:
        with self._lock:
            if not self.committed:
                self.expired = True
                if not self.cancel_reason:
                    self.cancel_reason = reason

    def can_commit(self, should_stop_fn: Callable[[], bool]) -> bool:
        with self._lock:
            if self.expired or self.committed:
                return False
            if time.monotonic() > self.deadline_monotonic:
                self.expired = True
                self.cancel_reason = self.cancel_reason or "task_deadline"
                return False
            return True

    def claim_commit(self, should_stop_fn: Callable[[], bool]) -> bool:
        with self._lock:
            if self.expired or self.committed:
                return False
            if time.monotonic() > self.deadline_monotonic:
                self.expired = True
                self.cancel_reason = self.cancel_reason or "task_deadline"
                return False
            self.committed = True
            return True


@dataclass
class CodingTask:
    task_id: str
    path: str
    purpose: str
    worker_id: str
    worker_title: str
    worker_role: str
    depends_on: list[str]
    required: bool = True
    syntax_validation: bool = True
    token_budget: int = 4096
    status: str = "pending"
    ui_state: str = "Waiting"
    attempts: int = 0
    repair_attempts: int = 0
    started_at: str | None = None
    completed_at: str | None = None
    elapsed_ms: int = 0
    output_files: list[str] = field(default_factory=list)
    file_hash: str = ""
    validation_status: str = "pending"
    failure_category: str = ""
    last_error: str = ""
    current_request: str = ""
    input_contract: dict[str, list[str]] = field(default_factory=dict)
    reused_from_checkpoint: bool = False
    timeout_source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "path": self.path,
            "purpose": self.purpose,
            "worker_id": self.worker_id,
            "worker_title": self.worker_title,
            "worker_role": self.worker_role,
            "depends_on": list(self.depends_on),
            "required": self.required,
            "syntax_validation": self.syntax_validation,
            "token_budget": self.token_budget,
            "status": self.status,
            "ui_state": self.ui_state,
            "attempts": self.attempts,
            "repair_attempts": self.repair_attempts,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "elapsed_ms": self.elapsed_ms,
            "output_files": list(self.output_files),
            "file_hash": self.file_hash,
            "validation_status": self.validation_status,
            "failure_category": self.failure_category,
            "last_error": self.last_error,
            "current_request": self.current_request,
            "input_contract": dict(self.input_contract),
            "reused_from_checkpoint": self.reused_from_checkpoint,
            "timeout_source": self.timeout_source,
        }


def classify_coder_failure(exc: BaseException | None, error_text: str = "") -> dict[str, Any]:
    """Classify an error into a failure category and determine whether it is recoverable."""
    if isinstance(exc, LLMCallError):
        kind = exc.kind
        if kind in {"authentication", "quota", "credits"}:
            return {
                "category": kind,
                "recoverable": False,
                "permanent_blocker": True,
                "action": "stop_immediately",
            }
        if kind in {"rate_limit", "connection", "provider"}:
            return {
                "category": kind,
                "recoverable": bool(exc.retryable),
                "permanent_blocker": False,
                "action": "backoff_retry",
            }
        if kind == "truncated":
            return {
                "category": "truncated_output",
                "recoverable": True,
                "permanent_blocker": False,
                "action": "compact_retry_or_continue",
            }
        if kind in {"invalid_json", "invalid_schema", "empty"}:
            return {
                "category": kind,
                "recoverable": True,
                "permanent_blocker": False,
                "action": "strict_json_retry",
            }
        if kind == "timeout":
            return {
                "category": "provider_timeout",
                "recoverable": bool(exc.retryable),
                "permanent_blocker": False,
                "action": "bounded_timeout_recovery",
            }
    blob = f"{exc or ''} {error_text}".lower()
    if "syntaxerror" in blob or "syntax error" in blob:
        return {
            "category": "syntax_error",
            "recoverable": True,
            "permanent_blocker": False,
            "action": "targeted_syntax_repair",
        }
    if "importerror" in blob or "modulenotfounderror" in blob or "cannot import name" in blob:
        return {
            "category": "import_error",
            "recoverable": True,
            "permanent_blocker": False,
            "action": "static_or_llm_import_repair",
        }
    if "timed out" in blob or "timeout" in blob:
        return {
            "category": "task_timeout",
            "recoverable": True,
            "permanent_blocker": False,
            "action": "checkpoint_and_isolate",
        }
    return {
        "category": "generation_error",
        "recoverable": True,
        "permanent_blocker": False,
        "action": "targeted_retry",
    }


def validate_module_contracts(
    path: str,
    content: str,
    completed_files: dict[str, str],
) -> list[str]:
    """Check Python syntax and verify local `from <mod> import <symbol>` contracts against completed modules."""
    if not path.endswith(".py"):
        return []
    try:
        tree = ast.parse(content, filename=path)
    except SyntaxError as exc:
        return [f"{path}: Python syntax error at line {exc.lineno}: {exc.msg}"]

    clean_path = path.replace("\\", "/")
    parts = list(Path(clean_path).with_suffix("").parts)
    is_init = bool(parts and parts[-1] == "__init__")
    current_mod = ".".join(parts[:-1] if is_init else parts)
    short_mod = parts[-2] if is_init and len(parts) > 1 else (parts[-1] if parts else "")

    issues: list[str] = []

    # 1. Package directory vs module file collision check
    if not is_init and parts:
        pkg_prefix = "/".join(parts) + "/"
        if any(f.replace("\\", "/").startswith(pkg_prefix) for f in completed_files):
            issues.append(f"{path}: module file collides with existing package directory '{pkg_prefix[:-1]}'")
    elif is_init and len(parts) > 1:
        parent_file = "/".join(parts[:-1]) + ".py"
        if parent_file in completed_files:
            issues.append(f"{path}: package directory collides with existing module file '{parent_file}'")

    exported_by_module: dict[str, set[str]] = {}
    imports_by_module: dict[str, set[str]] = {}
    for mod_path, mod_content in completed_files.items():
        if not mod_path.endswith(".py"):
            continue
        m_parts = list(Path(mod_path.replace("\\", "/")).with_suffix("").parts)
        m_init = bool(m_parts and m_parts[-1] == "__init__")
        mod_name = ".".join(m_parts[:-1] if m_init else m_parts)
        m_pkg_parts = m_parts[:-1]
        try:
            mod_tree = ast.parse(mod_content, filename=mod_path)
        except SyntaxError:
            continue
        names: set[str] = set()
        m_imports: set[str] = set()
        for node in mod_tree.body:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                names.add(node.name)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        names.add(target.id)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names.add(node.target.id)
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    base_pkg = m_pkg_parts[: max(0, len(m_pkg_parts) - (node.level - 1))]
                    if node.module:
                        m_imports.add(".".join([*base_pkg, node.module]))
                    else:
                        for alias in node.names:
                            m_imports.add(".".join([*base_pkg, alias.name]))
                elif node.module:
                    m_imports.add(node.module)
                    if m_pkg_parts:
                        m_imports.add(".".join([*m_pkg_parts, node.module]))
                for alias in node.names:
                    names.add(alias.asname or alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    m_imports.add(alias.name)
                    names.add(alias.asname or alias.name.split(".", 1)[0])
        exported_by_module[mod_name] = names
        imports_by_module[mod_name] = m_imports

    pkg_parts = parts[:-1]
    current_imports: set[str] = set()

    # 2. Inspect current file imports for self-imports, circular cycles, and missing exports
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            # Self-import detection
            if (node.level == 0 and (mod == current_mod or mod == short_mod)):
                issues.append(f"{path}: self-import detected (`from {mod} import ...`); a module cannot import from itself")
            elif node.level == 1 and not is_init:
                if mod == short_mod or (not mod and any(alias.name == short_mod for alias in node.names)):
                    issues.append(f"{path}: relative self-import detected; a module cannot import from itself")

            # Resolve target module(s) for circular & export checks
            candidate_mods: list[str] = []
            if node.level > 0:
                base_pkg = pkg_parts[: max(0, len(pkg_parts) - (node.level - 1))]
                if mod:
                    candidate_mods.append(".".join([*base_pkg, mod]))
                else:
                    for alias in node.names:
                        candidate_mods.append(".".join([*base_pkg, alias.name]))
            elif mod:
                candidate_mods.append(mod)
                if pkg_parts:
                    candidate_mods.append(".".join([*pkg_parts, mod]))

            for target_mod in candidate_mods:
                if target_mod in imports_by_module or target_mod in exported_by_module:
                    current_imports.add(target_mod)
                # Direct 2-hop circular dependency check
                if target_mod in imports_by_module and current_mod in imports_by_module[target_mod]:
                    issues.append(f"{path}: circular import cycle detected between `{current_mod}` and `{target_mod}`")

            # Missing export check against known completed modules
            resolved_export_mod = next((m for m in candidate_mods if m in exported_by_module), None)
            if resolved_export_mod and (node.level == 0 or mod):
                available = exported_by_module[resolved_export_mod]
                if available:
                    for alias in node.names:
                        if alias.name != "*" and alias.name not in available:
                            issues.append(
                                f"{path}: imports `{alias.name}` from `{resolved_export_mod}`, but `{resolved_export_mod}` only exports {sorted(available)[:10]}"
                            )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == current_mod or alias.name == short_mod:
                    issues.append(f"{path}: self-import detected (`import {alias.name}`); a module cannot import from itself")
                current_imports.add(alias.name)
                if alias.name in imports_by_module and current_mod in imports_by_module[alias.name]:
                    issues.append(f"{path}: circular import cycle detected between `{current_mod}` and `{alias.name}`")

    # Multi-hop circular import cycle check (DFS from current_mod)
    if current_mod and current_imports:
        graph = dict(imports_by_module)
        graph[current_mod] = current_imports
        stack: list[tuple[str, list[str]]] = [(nxt, [current_mod, nxt]) for nxt in sorted(current_imports) if nxt != current_mod]
        visited: set[str] = set()
        while stack:
            curr, chain = stack.pop()
            if curr == current_mod and len(chain) > 3:
                cycle_str = " -> ".join(chain)
                issues.append(f"{path}: circular import cycle detected ({cycle_str})")
                break
            if curr in visited:
                continue
            visited.add(curr)
            for nxt in sorted(graph.get(curr, set())):
                if nxt == current_mod and len(chain) >= 3:
                    cycle_str = " -> ".join([*chain, current_mod])
                    issues.append(f"{path}: circular import cycle detected ({cycle_str})")
                    stack.clear()
                    break
                if nxt not in visited and nxt in graph:
                    stack.append((nxt, [*chain, nxt]))

    return list(dict.fromkeys(issues))


def load_persisted_task_state(project_id: str) -> dict[str, Any]:
    """Load persisted task state from `<project_dir>/.aegis_coder_state.json`."""
    try:
        root = workspace_service.project_dir(project_id)
        state_file = root / STATE_FILENAME
        if not state_file.is_file():
            return {}
        data = json.loads(state_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_persisted_task_state(project_id: str, payload: dict[str, Any]) -> None:
    """Atomically persist task state to `<project_dir>/.aegis_coder_state.json`."""
    try:
        root = workspace_service.project_dir(project_id)
        state_file = root / STATE_FILENAME
        tmp_file = root / f"{STATE_FILENAME}.tmp"
        tmp_file.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        tmp_file.replace(state_file)
    except Exception:
        pass


def task_token_budget(path: str, role: str, base_budget: int) -> int:
    """Allocate a task-specific output token budget."""
    if role == "documentation" or path.lower().endswith(".md"):
        return min(base_budget, 2048)
    return base_budget


class CoderCoordinator:
    """Coordinates specialized coding workers with dependency-aware scheduling, hard deadlines, and checkpointing."""

    def __init__(
        self,
        *,
        project_id: str,
        context: dict[str, Any],
        max_workers: int = 3,
        stage_budget_seconds: float = 180.0,
        task_timeout_seconds: float = 90.0,
        checkpoint_reserve_seconds: float = 5.0,
    ) -> None:
        self.project_id = project_id
        self.context = context
        self.max_workers = max(1, min(int(max_workers), 8))
        self.stage_budget_seconds = max(1.0, float(stage_budget_seconds))
        self.task_timeout_seconds = max(0.5, float(task_timeout_seconds))
        self.checkpoint_reserve_seconds = max(0.0, float(checkpoint_reserve_seconds))
        self.started_monotonic = time.monotonic()
        self.stage_deadline_monotonic = self.started_monotonic + self.stage_budget_seconds
        self.lock = threading.Lock()
        self.tasks: dict[str, CodingTask] = {}
        self.task_order: list[str] = []
        self.file_ownership: dict[str, str] = {}
        self.guards: dict[str, TaskCommitGuard] = {}
        self.completed_files: dict[str, str] = {}
        self.unrepaired_files: dict[str, str] = {}
        self.file_hashes: dict[str, str] = {}
        self.calls: list[dict[str, Any]] = []
        self.notes: list[str] = []
        self.errors: list[str] = []
        self.fatal: LLMCallError | None = None
        self.stopped: bool = False
        self.timeout_source: str = ""
        self.checkpoint_status: str = "ready"
        self.integration_test_status: str = "pending"
        self._early_preview_started: bool = False

    def remaining_stage_seconds(self) -> float:
        return max(0.0, self.stage_deadline_monotonic - time.monotonic())

    def register_specs(self, specs: list[dict[str, Any]], base_file_budget: int) -> list[CodingTask]:
        """Register file specs into uniquely owned CodingTasks."""
        registered: list[CodingTask] = []
        for idx, spec in enumerate(specs, start=1):
            path = str(spec["path"]).strip()
            if path in self.file_ownership:
                raise ValueError(f"Duplicate file ownership requested for {path}")
            purpose = str(spec.get("purpose") or f"implement {path}")
            role = classify_worker_role(path, purpose)
            worker_def = WORKER_DEFINITIONS[role]
            task_id = f"task-{idx:02d}-{path.replace('/', '_').replace('.', '_')}"
            budget = task_token_budget(path, role, base_file_budget)
            task = CodingTask(
                task_id=task_id,
                path=path,
                purpose=purpose,
                worker_id=worker_def["worker_id"],
                worker_title=worker_def["title"],
                worker_role=role,
                depends_on=list(spec.get("depends_on") or []),
                required=bool(spec.get("required", True)),
                syntax_validation=bool(spec.get("syntax_validation", path.endswith(".py"))),
                token_budget=budget,
            )
            self.file_ownership[path] = task_id
            self.tasks[path] = task
            self.task_order.append(path)
            registered.append(task)
        return registered

    def restore_checkpoints(
        self,
        *,
        resuming: bool,
        feedback: Any,
        existing_file_reader: Callable[[str, str], str],
        python_parses_fn: Callable[[str], bool],
    ) -> None:
        """Restore valid checkpointed files so resume skips already-completed tasks."""
        persisted = load_persisted_task_state(self.project_id)
        persisted_tasks = persisted.get("tasks") if isinstance(persisted.get("tasks"), dict) else {}
        affected: set[str] = set()
        if isinstance(feedback, dict):
            fc = feedback.get("failure_context") if isinstance(feedback.get("failure_context"), dict) else {}
            for item in list(feedback.get("affected_files") or []) + list(fc.get("affected_files") or []):
                if isinstance(item, str) and item.strip():
                    affected.add(item.strip().replace("\\", "/").lstrip("./"))

        # Expand affected set to include circular import cycle partners
        try:
            from app.services.precheck import _python_files, _static_import_issues
            proj_dir = workspace_service.project_dir(self.project_id)
            if proj_dir.is_dir():
                issues = _static_import_issues(proj_dir, _python_files(proj_dir))
                for iss in issues:
                    if iss.get("kind") == "circular_import":
                        p1 = str(iss.get("path") or "").replace("\\", "/").lstrip("./")
                        p2 = str(iss.get("module_path") or "").replace("\\", "/").lstrip("./")
                        if p1 in affected or p2 in affected:
                            affected.add(p1)
                            affected.add(p2)
        except Exception:
            pass

        use_checkpoint = resuming or bool(feedback) or bool(context_flag := self.context.get("resume_from_checkpoint"))
        if not use_checkpoint:
            return

        # If feedback is present but affected set is empty, extract candidate paths from feedback traceback/errors
        if feedback and not affected:
            err_text = ""
            if isinstance(feedback, dict):
                fc = feedback.get("failure_context") if isinstance(feedback.get("failure_context"), dict) else {}
                err_text = " ".join([
                    str(feedback.get("summary") or ""),
                    str(fc.get("traceback") or ""),
                    str(fc.get("test_output") or ""),
                    " ".join(str(e) for e in (fc.get("errors") or feedback.get("details") or [])),
                ])
            for path in self.task_order:
                clean_p = path.replace("\\", "/")
                p_name = Path(clean_p).name
                if clean_p in err_text or (p_name and p_name in err_text):
                    affected.add(path)
            # If still nothing matched, mark files with syntax issues or test/main as affected
            if not affected:
                for path in self.task_order:
                    existing = existing_file_reader(self.project_id, path)
                    if not existing or not validate_file_content(path, existing)[0]:
                        affected.add(path)
                    elif "test" in path.lower() or "main" in path.lower():
                        affected.add(path)

        # Snapshot existing workspace files to evaluate contracts holistically
        existing_on_disk: dict[str, str] = {}
        for path in self.task_order:
            if path not in affected:
                content = existing_file_reader(self.project_id, path)
                if content:
                    existing_on_disk[path] = content

        for path in self.task_order:
            if path in affected:
                continue
            existing = existing_on_disk.get(path) or existing_file_reader(self.project_id, path)
            if not existing:
                continue
            is_valid, _, _ = validate_file_content(path, existing)
            if not is_valid:
                continue
            contract_issues = validate_module_contracts(path, existing, existing_on_disk)
            if contract_issues:
                continue
            task = self.tasks[path]
            digest = sha256_text(existing)
            prev_meta = persisted_tasks.get(path) if isinstance(persisted_tasks, dict) else None
            prev_hash = str(prev_meta.get("file_hash") or "") if isinstance(prev_meta, dict) else ""
            with self.lock:
                self.completed_files[path] = existing
                self.file_hashes[path] = digest
                task.status = "completed"
                task.ui_state = "Completed"
                task.validation_status = "verified_checkpoint"
                task.output_files = [path]
                task.file_hash = digest
                task.reused_from_checkpoint = True
                if prev_hash and prev_hash != digest:
                    self.notes.append(f"{path}: preserved valid user-modified file in workspace.")
                else:
                    self.notes.append(f"{path}: kept the file already in the workspace.")

    def build_worker_summary(self) -> dict[str, Any]:
        """Build real-time telemetry for the Command Center UI and persisted run state."""
        with self.lock:
            tasks_list = [self.tasks[p].to_dict() for p in self.task_order if p in self.tasks]
            active_tasks = [t for t in tasks_list if t["status"] in {"running", "waiting_for_provider", "recovering"}]
            completed_paths = [t["path"] for t in tasks_list if t["status"] == "completed"]
            failed_paths = [
                t["path"]
                for t in tasks_list
                if t["status"] in {"failed", "timed_out", "skipped_dependency", "skipped_deadline"}
            ]
            total_repairs = sum(int(t.get("repair_attempts") or 0) for t in tasks_list)
            workers_by_id: dict[str, dict[str, Any]] = {}
            for t in tasks_list:
                wid = t["worker_id"]
                current = workers_by_id.get(wid)
                # Prefer active task over completed/pending for worker card state
                if current is None or t["status"] in {"running", "waiting_for_provider", "recovering"}:
                    workers_by_id[wid] = {
                        "worker_id": wid,
                        "title": t["worker_title"],
                        "role": t["worker_role"],
                        "assigned_task": t["path"],
                        "task_id": t["task_id"],
                        "status": t["status"],
                        "ui_state": t["ui_state"],
                        "current_request": t["current_request"],
                        "elapsed_ms": t["elapsed_ms"],
                        "attempts": t["attempts"],
                        "repair_attempts": t["repair_attempts"],
                    }
            elapsed_s = round(max(0.0, time.monotonic() - self.started_monotonic), 2)
            remaining_s = round(self.remaining_stage_seconds(), 2)
            return {
                "stage_deadline_seconds": round(self.stage_budget_seconds, 1),
                "elapsed_seconds": elapsed_s,
                "remaining_seconds": remaining_s,
                "max_workers": self.max_workers,
                "active_worker_count": len(active_tasks),
                "workers": list(workers_by_id.values()),
                "tasks": tasks_list,
                "completed_files": completed_paths,
                "failed_files": failed_paths,
                "file_hashes": dict(self.file_hashes),
                "file_ownership": dict(self.file_ownership),
                "repair_attempts": total_repairs,
                "checkpoint_status": self.checkpoint_status,
                "integration_test_status": self.integration_test_status,
                "timeout_source": self.timeout_source,
            }

    def persist_state(self, note_progress_fn: Callable[[dict[str, Any], str], None] | None = None, message: str = "") -> dict[str, Any]:
        summary = self.build_worker_summary()
        save_persisted_task_state(
            self.project_id,
            {
                "project_id": self.project_id,
                "run_id": self.context.get("run_id") or "",
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "summary": summary,
                "tasks": {t["path"]: t for t in summary["tasks"]},
            },
        )
        if note_progress_fn is not None and message:
            note_progress_fn(self.context, message)
        return summary

    def execute_tasks(
        self,
        *,
        llm: Any,
        attempts: int,
        brief: dict[str, Any],
        feedback: Any,
        call_with_retries_fn: Callable[..., tuple[Any, list[dict[str, Any]], LLMCallError | None]],
        interface_lines_fn: Callable[[str, str], list[str]],
        existing_file_reader: Callable[[str, str], str],
        content_accept_fn: Callable[[dict[str, Any], str], str],
        recover_tail_fn: Callable[[str], str | None],
        python_parses_fn: Callable[[str], bool],
        checkpoint_file_fn: Callable[[dict[str, Any], str, str, str], None],
        should_stop_fn: Callable[[], bool],
        note_progress_fn: Callable[[dict[str, Any], str], None],
        prompt_feedback_fn: Callable[[Any], Any],
        can_continue_json_fn: Callable[[str], bool],
        stop_kinds: set[str],
        single_file_repair_fn: Callable[[CodingTask, str, list[str], TaskCommitGuard], tuple[str | None, list[dict[str, Any]]]] | None = None,
    ) -> dict[str, Any]:
        """Run ready tasks in parallel across specialized workers with per-task deadlines and atomic checkpoints."""
        pending_initial = [p for p in self.task_order if self.tasks[p].status == "pending"]
        if not pending_initial:
            self.checkpoint_status = "verified"
            self.persist_state(note_progress_fn, "All planned files verified from checkpoint.")
            return self.build_worker_summary()

        is_legacy_positional_queue = (
            hasattr(llm, "steps")
            and isinstance(getattr(llm, "steps", None), list)
            and not getattr(llm, "parallel_safe", False)
            and "coder_max_workers" not in self.context
        )
        effective_workers = 1 if is_legacy_positional_queue else min(self.max_workers, max(1, len(pending_initial)))
        adaptive_concurrency = effective_workers
        cooldown_until = 0.0
        consecutive_successes = 0

        failed_paths: set[str] = set()
        required_failed_halt = False
        in_flight: dict[concurrent.futures.Future[None], str] = {}

        def _run_single_task(task: CodingTask, guard: TaskCommitGuard, existing_for_prompt: str) -> None:
            path = task.path
            t0 = time.monotonic()
            task_retry_context: dict[str, str] = {"kind": "", "excerpt": ""}
            worker_def = WORKER_DEFINITIONS.get(task.worker_role, WORKER_DEFINITIONS["business_logic"])
            role_header = worker_def["instruction"]

            def task_should_stop() -> bool:
                return should_stop_fn() or not guard.can_commit(should_stop_fn)

            task_context = {
                **self.context,
                "should_stop": task_should_stop,
                "worker_id": task.worker_id,
                "worker_role": task.worker_role,
                "task_id": task.task_id,
            }

            def file_prompt(attempt: int) -> tuple[str, str]:
                with self.lock:
                    task.attempts = attempt
                    if attempt > 1:
                        task.status = "recovering"
                        task.ui_state = "Recovering"
                        task.current_request = f"Retry {attempt} for {path} ({task.worker_title})"
                    else:
                        task.status = "waiting_for_provider"
                        task.ui_state = "Waiting for provider"
                        task.current_request = f"Requesting {path} ({task.worker_title})"
                    task.elapsed_ms = int((time.monotonic() - t0) * 1000)
                excerpt = str(task_retry_context.get("excerpt") or "")
                continue_file = attempt > 1 and task_retry_context.get("kind") == "truncated" and can_continue_json_fn(excerpt)
                if continue_file:
                    system = f"{CODER_FILE_CONTINUE_SYSTEM}\n\n{role_header}"
                    body: dict[str, Any] = {
                        "path": path,
                        "worker_role": task.worker_role,
                        "incomplete_response": excerpt[:1800],
                        "instruction": "Return one complete JSON object for this same file.",
                    }
                elif attempt > 1:
                    system = f"{CODER_FILE_RETRY_SYSTEM}\n\n{role_header}"
                    body = {
                        "path": path,
                        "worker_role": task.worker_role,
                        "purpose": task.purpose,
                        "interfaces": task.input_contract,
                        "instruction": "Return a shorter complete file. The previous response was truncated or invalid.",
                    }
                    if excerpt and task_retry_context.get("kind") == "invalid_json":
                        body["rejected_response"] = excerpt[:400]
                        body["instruction"] = "The previous response was not one JSON object. Return only the file object."
                else:
                    system = f"{CODER_FILE_SYSTEM}\n\n{role_header}"
                    body = {
                        "path": path,
                        "worker_role": task.worker_role,
                        "purpose": task.purpose,
                        "depends_on": task.depends_on,
                        "objective": brief["objective"],
                        "requirements": brief["requirements"],
                        "steps": brief["steps"],
                        "interfaces": task.input_contract,
                        "feedback": prompt_feedback_fn(feedback),
                    }
                    if existing_for_prompt:
                        body["current_content"] = existing_for_prompt[:1200]
                return system, json.dumps(body)

            if not guard.can_commit(should_stop_fn):
                return

            # Reduce token budget slightly on truncation retry so model stays compact
            content, file_calls, file_error = call_with_retries_fn(
                llm,
                attempts=attempts,
                budget=task.token_budget,
                stage="file",
                target=path,
                prompt_for=file_prompt,
                accept=lambda body, expected=path: content_accept_fn(body, expected),
                context=task_context,
                retry_context=task_retry_context,
            )

            with self.lock:
                self.calls.extend(file_calls)
                task.elapsed_ms = int((time.monotonic() - t0) * 1000)

            if not guard.can_commit(should_stop_fn):
                with self.lock:
                    if task.status not in {"timed_out", "cancelled", "completed"}:
                        if guard.cancel_reason == "task_deadline":
                            task.status = "timed_out"
                            task.ui_state = "Failed"
                            task.failure_category = "task_timeout"
                            task.timeout_source = "task_deadline"
                            task.last_error = f"{path}: worker task timed out after {self.task_timeout_seconds:.1f}s"
                            self.errors.append(task.last_error)
                            failed_paths.add(path)
                        else:
                            task.status = "cancelled"
                            task.ui_state = "Cancelled"
                            task.failure_category = "cancelled"
                return

            if file_error is not None:
                err_text = str(file_error).lower()
                is_rate_limit = (
                    getattr(file_error, "status_code", None) == 429
                    or "rate limit" in err_text
                    or "quota" in err_text
                    or "429" in err_text
                )
                if is_rate_limit:
                    nonlocal adaptive_concurrency, cooldown_until, consecutive_successes
                    with self.lock:
                        adaptive_concurrency = max(1, adaptive_concurrency // 2)
                        retry_after = getattr(file_error, "retry_after", None)
                        try:
                            backoff = float(retry_after) if retry_after and float(retry_after) > 0 else 2.5
                        except (TypeError, ValueError):
                            backoff = 2.5
                        cooldown_until = max(cooldown_until, time.monotonic() + backoff)
                        consecutive_successes = 0

            if file_error is not None and file_error.kind in stop_kinds:
                info = classify_coder_failure(file_error)
                with self.lock:
                    self.fatal = file_error
                    task.status = "failed"
                    task.ui_state = "Failed"
                    task.failure_category = info["category"]
                    task.last_error = str(file_error)
                    task.completed_at = datetime.now(timezone.utc).isoformat()
                    failed_paths.add(path)
                return

            if content is None:
                info = classify_coder_failure(file_error)
                err_msg = str(file_error or f"{path}: file generation failed")
                with self.lock:
                    task.status = "failed"
                    task.ui_state = "Failed"
                    task.failure_category = info["category"]
                    task.last_error = err_msg
                    task.completed_at = datetime.now(timezone.utc).isoformat()
                    self.errors.append(err_msg)
                    failed_paths.add(path)
                return

            if path.endswith(".py"):
                recovered = recover_tail_fn(content)
                if recovered is not None:
                    with self.lock:
                        self.notes.append(f"{path}: removed a trailing JSON wrapper that is not valid Python")
                    content = recovered
                if single_file_repair_fn is None and int(self.context.get("max_syntax_repairs") or 0) > 0:
                    det_repaired, det_fixed, det_notes = repair_python_syntax_deterministically(path, content)
                    if det_fixed and det_repaired != content:
                        with self.lock:
                            self.notes.append(f"{path}: deterministically repaired syntax ({'; '.join(det_notes)})")
                        content = det_repaired

            # Contract & multi-language syntax validation before committing to shared workspace
            with self.lock:
                snapshot_completed = dict(self.completed_files)
            valid_ok, val_status, val_errors = validate_file_content(path, content)
            contract_issues = validate_module_contracts(path, content, snapshot_completed) if (path.endswith(".py") and valid_ok) else []
            syntax_ok = valid_ok and not contract_issues

            if (not syntax_ok) and single_file_repair_fn is not None and not is_legacy_positional_queue and guard.can_commit(should_stop_fn):
                with self.lock:
                    task.status = "recovering"
                    task.ui_state = "Recovering"
                    task.repair_attempts += 1
                    task.current_request = f"Repairing {path} ({task.worker_title})"
                all_repair_issues = list(val_errors) + list(contract_issues)
                repaired_content, repair_calls = single_file_repair_fn(task, content, all_repair_issues, guard)
                with self.lock:
                    self.calls.extend(repair_calls)
                if repaired_content is not None:
                    if path.endswith(".py") and repaired_content.strip() != content.strip():
                        det_rep2, det_fix2, _ = repair_python_syntax_deterministically(path, repaired_content)
                        if det_fix2:
                            repaired_content = det_rep2
                    repaired_ok, _, repaired_errors = validate_file_content(path, repaired_content)
                    repaired_contracts = validate_module_contracts(path, repaired_content, snapshot_completed) if (path.endswith(".py") and repaired_ok) else []
                    if repaired_ok and not repaired_contracts:
                        content = repaired_content
                        syntax_ok = True
                        contract_issues = []
                        val_errors = []
                    elif repaired_ok:
                        # Preserve the syntax-repaired content even if a module contract issue remains for integration repair
                        content = repaired_content
                        syntax_ok = False
                        contract_issues = repaired_contracts
                        val_errors = []
                    else:
                        syntax_ok = False
                        contract_issues = repaired_contracts
                        val_errors = repaired_errors

            if not syntax_ok and path.endswith(".py") and guard.can_commit(should_stop_fn) and bool(self.context.get("enforce_file_contracts")):
                try:
                    from app.services.file_contracts import synthesize_missing_file
                    synthesized = synthesize_missing_file(
                        path,
                        snapshot_completed,
                        plan=self.context.get("plan"),
                        user_request=self.context.get("user_request") or "",
                    )
                    if synthesized:
                        s_ok, _, _ = validate_file_content(path, synthesized)
                        s_issues = validate_module_contracts(path, synthesized, snapshot_completed)
                        if s_ok and not s_issues:
                            content = synthesized
                            syntax_ok = True
                            contract_issues = []
                            val_errors = []
                            with self.lock:
                                self.notes.append(f"{path}: autonomously resolved contract issue via contract synthesis.")
                except Exception:
                    pass

            if not guard.claim_commit(should_stop_fn):
                with self.lock:
                    if task.status not in {"timed_out", "cancelled", "completed"}:
                        task.status = "timed_out" if guard.cancel_reason == "task_deadline" else "cancelled"
                        task.ui_state = "Failed" if task.status == "timed_out" else "Cancelled"
                        task.timeout_source = guard.cancel_reason
                        failed_paths.add(path)
                return

            if syntax_ok:
                with self.lock:
                    task.ui_state = "Checkpointing"
                    self.checkpoint_status = f"saving:{path}"
                try:
                    checkpoint_res = checkpoint_file_fn(self.context, self.project_id, path, content)
                except TypeError:
                    checkpoint_res = checkpoint_file_fn(self.project_id, path, content)  # type: ignore[misc]
                file_exists_on_disk = checkpoint_res is not False
                if file_exists_on_disk and getattr(checkpoint_file_fn, "__name__", "") == "_checkpoint_generated_file":
                    try:
                        proj_root = workspace_service.project_dir(self.project_id)
                        file_exists_on_disk = (proj_root / path).is_file()
                    except Exception:
                        file_exists_on_disk = True

                with self.lock:
                    if file_exists_on_disk:
                        consecutive_successes += 1
                        if consecutive_successes >= 2:
                            adaptive_concurrency = min(effective_workers, adaptive_concurrency + 1)
                            consecutive_successes = 0
                        self.completed_files[path] = content
                        digest = sha256_text(content)
                        self.file_hashes[path] = digest
                        task.file_hash = digest
                        task.output_files = [path]
                        task.validation_status = "passed"
                        task.status = "completed"
                        task.ui_state = "Completed"
                        self.checkpoint_status = "saved"
                    else:
                        task.validation_status = "missing_on_disk"
                        task.status = "failed"
                        task.ui_state = "Failed"
                        task.failure_category = "checkpoint_error"
                        task.last_error = f"{path}: checkpoint save did not persist file to disk"
                        self.errors.append(task.last_error)
                        self.unrepaired_files[path] = content
                        failed_paths.add(path)
                    task.current_request = ""
                    task.completed_at = datetime.now(timezone.utc).isoformat()
                    task.elapsed_ms = int((time.monotonic() - t0) * 1000)
                self.persist_state(note_progress_fn, f"Saved {path} ({task.worker_title})")
            else:
                with self.lock:
                    is_contract = bool(contract_issues and not val_errors)
                    task.validation_status = "contract_error" if is_contract else "syntax_error"
                    task.status = "failed"
                    task.ui_state = "Failed"
                    task.failure_category = "circular_import" if is_contract else "syntax_error"
                    primary_err = contract_issues[0] if is_contract else (val_errors[0] if val_errors else "Generated file failed validation.")
                    task.last_error = primary_err if primary_err.startswith(f"{path}:") else f"{path}: {primary_err}"
                    self.errors.append(task.last_error)
                    self.unrepaired_files[path] = content
                    failed_paths.add(path)
                    task.current_request = ""
                    task.completed_at = datetime.now(timezone.utc).isoformat()
                    task.elapsed_ms = int((time.monotonic() - t0) * 1000)
                self.persist_state(note_progress_fn, f"Validation failed for {path} ({task.worker_title})")

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=effective_workers, thread_name_prefix="aegis-coder-worker")
        try:
            while True:
                with self.lock:
                    # 1. Propagate dependency failures
                    changed = True
                    while changed:
                        changed = False
                        for path in self.task_order:
                            t = self.tasks[path]
                            if t.status != "pending":
                                continue
                            failed_dep = next(
                                (dep for dep in t.depends_on if dep in failed_paths and self.tasks.get(dep, t).required),
                                None,
                            )
                            if failed_dep:
                                t.status = "skipped_dependency"
                                t.ui_state = "Failed"
                                t.failure_category = "dependency_failed"
                                t.last_error = f"{path}: skipped because required dependency {failed_dep} did not complete"
                                failed_paths.add(path)
                                changed = True

                    # Check if any required task failed
                    any_required_failed = any(
                        p in failed_paths and self.tasks[p].required for p in self.task_order
                    )
                    if any_required_failed:
                        required_failed_halt = True

                # 2. Check cancellation / fatal error
                if self.fatal is not None:
                    for fut, f_path in list(in_flight.items()):
                        self.guards[f_path].mark_expired("fatal_error")
                    break

                has_pending = any(self.tasks[p].status == "pending" for p in self.task_order)
                if should_stop_fn() and has_pending and not in_flight:
                    with self.lock:
                        self.stopped = True
                        self.errors.append("Generation stopped before the next file. Completed files were kept.")
                        for path in self.task_order:
                            t = self.tasks[path]
                            if t.status == "pending":
                                t.status = "cancelled"
                                t.ui_state = "Cancelled"
                    break

                # 3. Check overall stage deadline before scheduling new work
                rem_stage = self.remaining_stage_seconds()
                can_schedule_more = (
                    rem_stage > self.checkpoint_reserve_seconds
                    and not required_failed_halt
                    and not should_stop_fn()
                )
                if rem_stage <= self.checkpoint_reserve_seconds:
                    with self.lock:
                        self.timeout_source = self.timeout_source or "stage_deadline"
                        for path in self.task_order:
                            t = self.tasks[path]
                            if t.status == "pending":
                                t.status = "skipped_deadline"
                                t.ui_state = "Failed"
                                t.failure_category = "stage_deadline_exhausted"
                                t.timeout_source = "stage_deadline"
                                t.last_error = f"{path}: stage deadline budget exhausted before scheduling"
                                self.errors.append(t.last_error)
                                failed_paths.add(path)
                elif required_failed_halt and not in_flight:
                    with self.lock:
                        for path in self.task_order:
                            t = self.tasks[path]
                            if t.status == "pending":
                                t.status = "skipped_dependency"
                                t.ui_state = "Failed"
                                t.failure_category = "required_prerequisite_failed"
                                failed_paths.add(path)

                # 4. Schedule ready tasks up to adaptive_concurrency
                now_m = time.monotonic()
                if can_schedule_more and now_m < cooldown_until and not in_flight:
                    time.sleep(0.05)
                elif can_schedule_more and now_m >= cooldown_until and len(in_flight) < adaptive_concurrency:
                    with self.lock:
                        ready_tasks: list[CodingTask] = []
                        for path in self.task_order:
                            t = self.tasks[path]
                            if t.status != "pending":
                                continue
                            deps_satisfied = all(
                                (dep in self.completed_files or dep not in self.tasks)
                                for dep in t.depends_on
                            )
                            if deps_satisfied:
                                ready_tasks.append(t)

                    slots = adaptive_concurrency - len(in_flight)
                    for task in ready_tasks[:slots]:
                        rem = self.remaining_stage_seconds()
                        if rem <= self.checkpoint_reserve_seconds:
                            break
                        task_budget_sec = min(self.task_timeout_seconds, max(0.2, rem))
                        guard = TaskCommitGuard(
                            task_id=task.task_id,
                            path=task.path,
                            deadline_monotonic=time.monotonic() + task_budget_sec,
                        )
                        with self.lock:
                            self.guards[task.path] = guard
                            interfaces: dict[str, list[str]] = {}
                            for dep in task.depends_on:
                                dep_source = self.completed_files.get(dep) or (
                                    existing_file_reader(self.project_id, dep) if feedback else ""
                                )
                                if dep_source:
                                    interfaces[dep] = interface_lines_fn(dep, dep_source)
                            task.input_contract = interfaces
                            task.status = "running"
                            task.ui_state = "Generating"
                            task.started_at = datetime.now(timezone.utc).isoformat()
                            task.current_request = f"Generating {task.path} ({task.worker_title})"

                        existing_for_prompt = existing_file_reader(self.project_id, task.path) if feedback else ""
                        self.persist_state(
                            note_progress_fn,
                            f"Waiting for the model to write {task.path}",
                        )
                        fut = executor.submit(_run_single_task, task, guard, existing_for_prompt)
                        in_flight[fut] = task.path

                if not in_flight:
                    # Check if any pending tasks remain that can never become ready
                    with self.lock:
                        still_pending = [
                            p for p in self.task_order if self.tasks[p].status == "pending"
                        ]
                        if not still_pending or not can_schedule_more:
                            break
                        # Break deadlock if any unscheduled task has unsatisfied deps
                        for p in still_pending:
                            t = self.tasks[p]
                            t.status = "skipped_dependency"
                            t.ui_state = "Failed"
                            failed_paths.add(p)
                        break

                # 5. Wait briefly for active workers & enforce per-task deadlines
                done, _ = concurrent.futures.wait(
                    list(in_flight.keys()),
                    timeout=0.03,
                    return_when=concurrent.futures.FIRST_COMPLETED,
                )
                for fut in done:
                    in_flight.pop(fut, None)
                    try:
                        fut.result()
                    except Exception as exc:  # noqa: BLE001
                        with self.lock:
                            self.errors.append(str(exc))

                now_m = time.monotonic()
                for fut, f_path in list(in_flight.items()):
                    guard = self.guards[f_path]
                    if now_m > guard.deadline_monotonic:
                        guard.mark_expired("task_deadline")
                        in_flight.pop(fut, None)
                        with self.lock:
                            t = self.tasks[f_path]
                            t.status = "timed_out"
                            t.ui_state = "Failed"
                            t.failure_category = "task_timeout"
                            t.timeout_source = "task_deadline"
                            t.completed_at = datetime.now(timezone.utc).isoformat()
                            t.elapsed_ms = int((now_m - self.started_monotonic) * 1000)
                            t.last_error = f"{f_path}: worker task timed out after {self.task_timeout_seconds:.1f}s"
                            self.timeout_source = self.timeout_source or "task_deadline"
                            self.errors.append(t.last_error)
                            failed_paths.add(f_path)
                        self.persist_state(note_progress_fn, f"Worker timed out on {f_path}; preserving completed files.")
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

        self.persist_state()
        return self.build_worker_summary()
