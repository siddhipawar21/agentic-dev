"""Focused regression tests for the parallel multi-agent CoderCoordinator architecture.

All model responses in these unit tests are explicitly mocked (`_ParallelScriptedLLM`).
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import pytest

from app.agents.coder import CoderAgent
from app.agents.coder_coordinator import (
    CoderCoordinator,
    TaskCommitGuard,
    build_raw_manifest_from_plan,
    classify_worker_role,
    infer_plan_dependencies,
    load_persisted_task_state,
)
from app.agents.llm import LLMCallError
from app.evaluation.harness import evaluation_harness
from app.services.workspace import workspace_service


def _file_json(path: str, content: str) -> str:
    return json.dumps({"path": path, "content": content, "complete": True})


class _ParallelScriptedLLM:
    """Thread-safe mocked LLM that dispatches responses by target path and tracks concurrency."""

    parallel_safe = True

    def __init__(
        self,
        handlers: dict[str, Any],
        *,
        manifest_response: str | None = None,
        repair_response: str | None = None,
        provider_name: str = "openai",
    ) -> None:
        self.handlers = handlers
        self.manifest_response = manifest_response
        self.repair_response = repair_response
        self.name = provider_name
        self._lock = threading.Lock()
        self.active_calls = 0
        self.max_concurrent_calls = 0
        self.total_calls = 0
        self.calls_by_path: dict[str, int] = {}
        self.prompts_by_path: dict[str, list[dict[str, Any]]] = {}
        self.extra_bodies: list[dict[str, Any] | None] = []

    def complete(
        self,
        system: str,
        user: str,
        max_output_tokens: int | None = None,
        request_extra_body: dict[str, Any] | None = None,
    ) -> tuple[str, dict[str, Any]]:
        with self._lock:
            self.active_calls += 1
            self.total_calls += 1
            if self.active_calls > self.max_concurrent_calls:
                self.max_concurrent_calls = self.active_calls
            self.extra_bodies.append(request_extra_body)

        try:
            sys_lower = system.lower()
            if "manifest" in sys_lower and "return one complete json object for the single requested file" not in sys_lower:
                if isinstance(self.manifest_response, Exception):
                    raise self.manifest_response
                if callable(self.manifest_response):
                    return self.manifest_response(system, user)
                return str(self.manifest_response or '{"files":[]}'), {"source": "mock", "finish_reason": "stop"}

            if "repair" in sys_lower or "syntax_errors" in user or "test_failure" in user:
                if isinstance(self.repair_response, Exception):
                    raise self.repair_response
                if callable(self.repair_response):
                    return self.repair_response(system, user)
                return str(self.repair_response or '{"files":[]}'), {"source": "mock", "finish_reason": "stop"}

            body = json.loads(user)
            path = str(body.get("path") or "")
            with self._lock:
                attempt_idx = self.calls_by_path.get(path, 0)
                self.calls_by_path[path] = attempt_idx + 1
                self.prompts_by_path.setdefault(path, []).append(body)

            handler = self.handlers.get(path)
            if isinstance(handler, list):
                step = handler[min(attempt_idx, len(handler) - 1)]
            else:
                step = handler

            if isinstance(step, Exception):
                raise step
            if callable(step):
                res = step(system, user, attempt_idx)
                if isinstance(res, tuple):
                    return res
                return str(res), {"source": "mock", "finish_reason": "stop"}
            return _file_json(path, str(step)), {"source": "mock", "finish_reason": "stop"}
        finally:
            with self._lock:
                self.active_calls -= 1


def test_1_independent_tasks_execute_concurrently_and_2_dependent_tasks_wait(monkeypatch):
    """Tests #1 & #2: Independent tasks execute concurrently across specialized workers; dependent tasks wait for contracts."""
    workspace_service.remove_project_dir("par-concurrent")
    barrier = threading.Barrier(2, timeout=3.0)

    def slow_logic_a(_sys: str, _usr: str, _att: int) -> str:
        barrier.wait()
        return _file_json("app/scoring.py", "from app.models import Incident\n\ndef compute_score(inc: Incident) -> int:\n    return 42\n")

    def slow_logic_b(_sys: str, _usr: str, _att: int) -> str:
        barrier.wait()
        return _file_json("app/resources.py", "from app.models import Incident\n\ndef allocate(inc: Incident) -> str:\n    return 'unit-1'\n")

    manifest = json.dumps(
        {
            "files": [
                {"path": "app/models.py", "purpose": "foundation model", "depends_on": [], "syntax_validation": True, "required": True},
                {"path": "app/scoring.py", "purpose": "scoring logic", "depends_on": ["app/models.py"], "syntax_validation": True, "required": True},
                {"path": "app/resources.py", "purpose": "resource logic", "depends_on": ["app/models.py"], "syntax_validation": True, "required": True},
                {
                    "path": "app/main.py",
                    "purpose": "API wiring",
                    "depends_on": ["app/models.py", "app/scoring.py", "app/resources.py"],
                    "syntax_validation": True,
                    "required": True,
                },
            ]
        }
    )
    llm = _ParallelScriptedLLM(
        {
            "app/models.py": "class Incident:\n    def __init__(self, severity: int = 1) -> None:\n        self.severity = severity\n",
            "app/scoring.py": slow_logic_a,
            "app/resources.py": slow_logic_b,
            "app/main.py": "from app.models import Incident\nfrom app.scoring import compute_score\nfrom app.resources import allocate\n",
        },
        manifest_response=manifest,
    )
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)
    result = CoderAgent().run(
        {
            "project_id": "par-concurrent",
            "session_id": "s1",
            "user_request": "Build incident triage service",
            "plan": {"project_objective": "Incident triage"},
            "coder_max_workers": 3,
        }
    )
    assert result["generation_status"] == "ok"
    # app/scoring.py and app/resources.py ran simultaneously (barrier of 2 succeeded and max_concurrent_calls >= 2)
    assert llm.max_concurrent_calls >= 2
    # Dependent task app/main.py waited until app/models.py, app/scoring.py, and app/resources.py finished
    main_prompt = llm.prompts_by_path["app/main.py"][0]
    assert "app/models.py" in main_prompt["interfaces"]
    assert "app/scoring.py" in main_prompt["interfaces"]
    assert "app/resources.py" in main_prompt["interfaces"]
    assert "def compute_score(inc)" in main_prompt["interfaces"]["app/scoring.py"]
    assert "def allocate(inc)" in main_prompt["interfaces"]["app/resources.py"]

    # Specialized worker roles were assigned
    tasks_by_path = {t["path"]: t for t in result["task_manifest"]}
    assert tasks_by_path["app/models.py"]["worker_role"] == "backend_foundation"
    assert tasks_by_path["app/scoring.py"]["worker_role"] == "business_logic"
    assert tasks_by_path["app/resources.py"]["worker_role"] == "business_logic"
    assert tasks_by_path["app/main.py"]["worker_role"] == "api_integration"


def test_3_conflicting_file_ownership_and_concurrent_atomic_writes_are_prevented():
    """Test #3: Exclusive file ownership prevents duplicate tasks and atomic writes prevent file corruption."""
    workspace_service.remove_project_dir("par-ownership")
    coord = CoderCoordinator(project_id="par-ownership", context={"project_id": "par-ownership"})
    with pytest.raises(ValueError, match="Duplicate file ownership"):
        coord.register_specs(
            [
                {"path": "app/models.py", "purpose": "first", "depends_on": [], "required": True},
                {"path": "app/models.py", "purpose": "duplicate", "depends_on": [], "required": True},
            ],
            4096,
        )

    # Concurrent atomic writes to the same file never leave partial content or temp files
    errors: list[Exception] = []

    def writer(idx: int) -> None:
        try:
            content = f"VALUE = {idx}\n" * 50
            workspace_service.write_file("par-ownership", "app/shared.py", content)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    final_text = workspace_service.read_file("par-ownership", "app/shared.py")
    assert len(set(final_text.strip().splitlines())) == 1
    assert workspace_service.existing_files("par-ownership") == ["app/shared.py"]


def test_4_worker_timeout_does_not_cancel_unrelated_valid_tasks_and_6_valid_files_survive(monkeypatch):
    """Tests #4, #6, & #13: Worker timeout isolates only the slow worker, valid sibling files survive, and stale worker cannot overwrite."""
    workspace_service.remove_project_dir("par-timeout-isolation")
    late_write_attempted = {"done": False}

    def slow_worker(_sys: str, _usr: str, _att: int) -> str:
        time.sleep(0.75)
        late_write_attempted["done"] = True
        return _file_json("app/slow_service.py", "LATE_OVERWRITE = True\n")

    manifest = json.dumps(
        {
            "files": [
                {"path": "app/models.py", "purpose": "fast foundation", "depends_on": [], "syntax_validation": True, "required": True},
                {"path": "app/slow_service.py", "purpose": "slow service", "depends_on": [], "syntax_validation": True, "required": True},
            ]
        }
    )
    llm = _ParallelScriptedLLM(
        {
            "app/models.py": "class FastModel:\n    pass\n",
            "app/slow_service.py": slow_worker,
        },
        manifest_response=manifest,
    )
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)
    result = CoderAgent().run(
        {
            "project_id": "par-timeout-isolation",
            "session_id": "s1",
            "user_request": "Test worker timeout isolation",
            "plan": {},
            "coder_max_workers": 2,
            "coder_task_timeout_seconds": 0.5,
            "coder_batch_timeout_seconds": 10.0,
            "coder_checkpoint_reserve_seconds": 0.1,
            "coder_file_max_retries": 0,
        }
    )
    assert result["generation_status"] == "failed"
    # Fast sibling task survived and was checkpointed to disk
    assert "app/models.py" in workspace_service.existing_files("par-timeout-isolation")
    assert "class FastModel" in workspace_service.read_file("par-timeout-isolation", "app/models.py")
    # Timed-out task was NOT written even after the background thread finished
    time.sleep(0.35)
    assert late_write_attempted["done"] is True
    assert "app/slow_service.py" not in workspace_service.existing_files("par-timeout-isolation")
    tasks_by_path = {t["path"]: t for t in result["task_manifest"]}
    assert tasks_by_path["app/models.py"]["status"] == "completed"
    assert tasks_by_path["app/slow_service.py"]["status"] == "timed_out"
    assert tasks_by_path["app/slow_service.py"]["timeout_source"] == "task_deadline"


def test_5_overall_deadline_stops_scheduling_new_work(monkeypatch):
    """Test #5: Overall stage deadline stops scheduling new tasks when remaining budget <= reserve."""
    workspace_service.remove_project_dir("par-stage-deadline")

    def first_file(_sys: str, _usr: str, _att: int) -> str:
        time.sleep(0.35)
        return _file_json("app/models.py", "class Item:\n    pass\n")

    manifest = json.dumps(
        {
            "files": [
                {"path": "app/models.py", "purpose": "models", "depends_on": [], "syntax_validation": True, "required": True},
                {"path": "app/main.py", "purpose": "main", "depends_on": ["app/models.py"], "syntax_validation": True, "required": True},
            ]
        }
    )
    llm = _ParallelScriptedLLM(
        {
            "app/models.py": first_file,
            "app/main.py": "from app.models import Item\n",
        },
        manifest_response=manifest,
    )
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)
    result = CoderAgent().run(
        {
            "project_id": "par-stage-deadline",
            "session_id": "s1",
            "user_request": "Test stage deadline",
            "plan": {},
            "coder_max_workers": 2,
            "coder_batch_timeout_seconds": 1.0,
            "coder_checkpoint_reserve_seconds": 0.75,
            "coder_task_timeout_seconds": 1.0,
            "coder_file_max_retries": 0,
        }
    )
    assert result["generation_status"] == "failed"
    assert "app/models.py" in workspace_service.existing_files("par-stage-deadline")
    assert "app/main.py" not in llm.calls_by_path
    tasks_by_path = {t["path"]: t for t in result["task_manifest"]}
    assert tasks_by_path["app/main.py"]["status"] == "skipped_deadline"
    assert result["worker_summary"]["timeout_source"] == "stage_deadline"


def test_7_truncated_json_triggers_smaller_bounded_retry_and_8_required_dep_failure_stops_dependents(monkeypatch):
    """Tests #7 & #8: Truncated JSON retries with capped reasoning; required dependency failure skips dependents."""
    workspace_service.remove_project_dir("par-trunc-and-dep")
    trunc_err = LLMCallError(
        "truncated",
        "Hit completion token limit",
        usage={"finish_reason": "length", "completion_tokens": 4096, "response_fingerprint": "fp-trunc-1"},
        retryable=True,
    )
    trunc_err_2 = LLMCallError(
        "truncated",
        "Hit completion token limit again",
        usage={"finish_reason": "length", "completion_tokens": 4096, "response_fingerprint": "fp-trunc-2"},
        retryable=True,
    )
    manifest = json.dumps(
        {
            "files": [
                {"path": "app/models.py", "purpose": "models", "depends_on": [], "syntax_validation": True, "required": True},
                {"path": "app/scoring.py", "purpose": "scoring", "depends_on": ["app/models.py"], "syntax_validation": True, "required": True},
                {"path": "app/main.py", "purpose": "api", "depends_on": ["app/scoring.py"], "syntax_validation": True, "required": True},
            ]
        }
    )
    llm = _ParallelScriptedLLM(
        {
            "app/models.py": [trunc_err, "class Incident:\n    pass\n"],
            "app/scoring.py": [trunc_err, trunc_err_2],
            "app/main.py": "from app.scoring import score\n",
        },
        manifest_response=manifest,
        provider_name="openrouter",
    )
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)
    result = CoderAgent().run(
        {
            "project_id": "par-trunc-and-dep",
            "session_id": "s1",
            "user_request": "Test truncation retry and dep failure",
            "plan": {},
            "coder_max_workers": 2,
            "coder_file_max_retries": 1,
        }
    )
    # app/models.py succeeded on retry 2 with shorter prompt and OpenRouter max_tokens reasoning cap
    assert llm.calls_by_path["app/models.py"] == 2
    assert "shorter" in llm.prompts_by_path["app/models.py"][1]["instruction"].lower()
    assert any(eb == {"reasoning_mode": "max_tokens", "reasoning": {"max_tokens": 256}} for eb in llm.extra_bodies)
    # app/scoring.py exhausted retries -> dependent app/main.py was NEVER requested!
    assert "app/main.py" not in llm.calls_by_path
    tasks_by_path = {t["path"]: t for t in result["task_manifest"]}
    assert tasks_by_path["app/main.py"]["status"] == "skipped_dependency"
    assert result["generation_status"] == "failed"


def test_9_recoverable_failure_and_14_integration_tests_execute_and_auto_repair(monkeypatch):
    """Tests #9, #14, & #15: Integration tests execute against assembled workspace and auto-repair code defects."""
    workspace_service.remove_project_dir("par-integration-repair")
    manifest = json.dumps(
        {
            "files": [
                {"path": "app/__init__.py", "purpose": "pkg", "depends_on": [], "syntax_validation": True, "required": True},
                {"path": "app/calc.py", "purpose": "calculator", "depends_on": ["app/__init__.py"], "syntax_validation": True, "required": True},
                {"path": "tests/test_calc.py", "purpose": "tests", "depends_on": ["app/calc.py"], "syntax_validation": True, "required": True},
            ]
        }
    )
    # Initially app/calc.py has a wrong return value (returns 0 instead of a + b); integration repair fixes it
    fixed_calc = json.dumps(
        {
            "files": [
                {
                    "path": "app/calc.py",
                    "content": "def add(a: int, b: int) -> int:\n    return a + b\n",
                }
            ]
        }
    )
    llm = _ParallelScriptedLLM(
        {
            "app/__init__.py": "",
            "app/calc.py": "def add(a: int, b: int) -> int:\n    return 0\n",
            "tests/test_calc.py": "from app.calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        },
        manifest_response=manifest,
        repair_response=fixed_calc,
    )
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)
    result = CoderAgent().run(
        {
            "project_id": "par-integration-repair",
            "session_id": "s1",
            "user_request": "Build calculator",
            "plan": {"project_objective": "Calculator"},
            "coder_max_workers": 2,
            "max_syntax_repairs": 2,
            "run_coder_integration_tests": True,
        }
    )
    assert result["generation_status"] == "ok"
    assert result["worker_summary"]["integration_test_status"] == "passed"
    assert result["integration_test_results"]["status"] == "PASS"
    assert result["integration_test_results"]["tests_passed"] == 1
    assert "return a + b" in workspace_service.read_file("par-integration-repair", "app/calc.py")

    # Test #15: Evaluation harness requires actual executed passing tests
    workspace_service.write_file("par-integration-repair", "README.md", "# Calculator\n")
    eval_res = evaluation_harness.run(
        {
            "generated_files": result["generated_files"] + ["README.md"],
            "workspace": result["workspace"],
            "plan": {"expected_output": "python tests"},
            "test_results": result["integration_test_results"],
            "review_results": {"status": "PASS", "issues": []},
            "generation_status": result["generation_status"],
            "missing_required_files": result["missing_required_files"],
        }
    )
    assert eval_res["status"] == "PASS"


def test_10_permanent_provider_failure_stops_without_retries_and_11_cancellation_prevents_writes(monkeypatch):
    """Tests #10 & #11: Permanent auth/quota failure does not retry; cancellation prevents subsequent writes."""
    workspace_service.remove_project_dir("par-perm-auth")
    auth_err = LLMCallError("authentication", "Invalid API key", retryable=False)
    manifest = json.dumps(
        {
            "files": [
                {"path": "app/models.py", "purpose": "models", "depends_on": [], "syntax_validation": True, "required": True},
            ]
        }
    )
    llm = _ParallelScriptedLLM({"app/models.py": auth_err}, manifest_response=manifest)
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)
    with pytest.raises(LLMCallError) as exc_info:
        CoderAgent().run(
            {
                "project_id": "par-perm-auth",
                "session_id": "s1",
                "user_request": "Build app",
                "plan": {},
                "coder_file_max_retries": 3,
            }
        )
    assert exc_info.value.kind == "authentication"
    assert llm.calls_by_path["app/models.py"] == 1

    # Test #11: Cancellation prevents subsequent writes
    workspace_service.remove_project_dir("par-cancel-guard")
    guard = TaskCommitGuard(task_id="t1", path="app/models.py", deadline_monotonic=time.monotonic() + 30.0)
    guard.mark_expired("cancelled")
    assert guard.claim_commit(lambda: True) is False


def test_12_resume_skips_verified_completed_tasks_and_preserves_hashes(monkeypatch):
    """Test #12: Resume verifies existing files + hashes and schedules only unfinished tasks."""
    workspace_service.remove_project_dir("par-resume-hash")
    models_src = "class Record:\n    id: int = 1\n"
    workspace_service.write_file("par-resume-hash", "app/models.py", models_src)

    plan = {
        "project_objective": "Record API",
        "files": ["app/models.py", "app/scoring.py", "app/main.py"],
    }
    llm = _ParallelScriptedLLM(
        {
            "app/models.py": "raise AssertionError('should not regenerate app/models.py')",
            "app/scoring.py": "from app.models import Record\n\ndef score(r: Record) -> int:\n    return r.id\n",
            "app/main.py": "from app.models import Record\nfrom app.scoring import score\n",
        },
        provider_name="openrouter",
    )
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)
    result = CoderAgent().run(
        {
            "project_id": "par-resume-hash",
            "session_id": "s1",
            "user_request": "Resume record API",
            "plan": plan,
            "plan_approved": True,
            "reexecution_target": "coder",
            "coder_max_workers": 3,
        }
    )
    assert result["generation_status"] == "ok"
    # app/models.py was NOT requested from the LLM; deterministic plan manifest skipped the manifest LLM call too!
    assert "app/models.py" not in llm.calls_by_path
    assert llm.total_calls == 2  # only app/scoring.py and app/main.py!
    persisted = load_persisted_task_state("par-resume-hash")
    assert persisted["tasks"]["app/models.py"]["reused_from_checkpoint"] is True
    assert len(persisted["tasks"]["app/models.py"]["file_hash"]) == 64
    assert persisted["tasks"]["app/scoring.py"]["status"] == "completed"
    assert persisted["tasks"]["app/main.py"]["status"] == "completed"
