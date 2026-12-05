"""Incremental coder generation. Model responses are scripted."""

from __future__ import annotations

import json

import pytest

from app.agents.coder import CoderAgent
from app.agents.llm import LLMCallError, parse_complete_json_object
from app.config import get_settings
from app.evaluation.harness import evaluation_harness
from app.services.workspace import workspace_service


MODELS = 'class Item:\n    """record"""\n\n    def __init__(self) -> None:\n        self.name = "MODELS_BODY_SENTINEL"\n'
APP = "from src.models import Item\n\ndef build() -> Item:\n    return Item()\n"
TEST = "from src.app import build\n\ndef test_build():\n    assert build().name == \"MODELS_BODY_SENTINEL\"\n"
FILES = {"src/models.py": MODELS, "src/app.py": APP, "tests/test_app.py": TEST}


def _manifest(*specs: dict) -> str:
    return json.dumps({"files": list(specs)})


def _spec(path: str, depends_on: list[str] | None = None, required: bool = True) -> dict:
    return {
        "path": path,
        "purpose": f"implement {path}",
        "depends_on": depends_on or [],
        "syntax_validation": path.endswith(".py"),
        "required": required,
    }


def _file(path: str, content: str) -> str:
    return json.dumps({"path": path, "content": content, "complete": True})


def _truncated(target: str) -> LLMCallError:
    return LLMCallError(
        "truncated",
        "The model hit its completion-token limit before the response was complete.",
        usage={"finish_reason": "length", "completion_tokens": 4096, "target": target},
        retryable=True,
    )


class _QueueLLM:
    def __init__(self, steps: list) -> None:
        self.steps = steps
        self.calls = 0
        self.budgets: list[int | None] = []
        self.systems: list[str] = []
        self.users: list[str] = []
        self.name = "openai"

    def complete(self, system: str, user: str, max_output_tokens: int | None = None):
        self.budgets.append(max_output_tokens)
        self.systems.append(system)
        self.users.append(user)
        if self.calls >= len(self.steps):
            raise AssertionError(f"unexpected coder call {self.calls + 1}")
        step = self.steps[self.calls]
        self.calls += 1
        if isinstance(step, Exception):
            raise step
        if callable(step):
            return step(system, user)
        return step, {"source": "test", "finish_reason": "stop"}


def _run(monkeypatch, project_id: str, steps: list, **context):
    llm = _QueueLLM(steps)
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)
    result = CoderAgent().run(
        {
            "user_request": "Build a tested records module",
            "project_id": project_id,
            "session_id": "incremental",
            "plan": {
                "project_objective": "Store records",
                "requirements_summary": ["create an item", "test it"],
                "implementation_steps": ["add a model", "add a function", "add a test"],
                "files": list(FILES),
            },
            **context,
        }
    )
    return result, llm


def _project_manifest() -> str:
    return _manifest(
        _spec("src/models.py"),
        _spec("src/app.py", ["src/models.py"]),
        _spec("tests/test_app.py", ["src/app.py"]),
    )


def _serve_files(system: str, user: str):
    if "manifest" in system.lower():
        return _project_manifest(), {"source": "test", "finish_reason": "stop"}
    data = json.loads(user)
    path = data["path"]
    return _file(path, FILES[path]), {"source": "test", "finish_reason": "stop"}


def test_coder_budgets_are_separate_from_the_planner():
    settings = get_settings()
    assert settings.planner_max_output_tokens == 4096
    assert settings.coder_manifest_max_output_tokens == 2048
    assert settings.coder_file_max_output_tokens == 4096
    assert settings.coder_file_max_retries == 1
    assert settings.max_syntax_repairs == 2
    assert settings.coder_max_project_attempts == 1
    assert settings.max_iterations == 3


def test_several_files_follow_dependencies_and_keep_context_small(monkeypatch):
    result, llm = _run(monkeypatch, "inc-several", [_serve_files, _serve_files, _serve_files, _serve_files])
    assert result["generation_status"] == "ok"
    assert result["incomplete"] is False
    requested = []
    for user in llm.users:
        try:
            data = json.loads(user)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("path") in FILES:
            requested.append(data["path"])
    assert requested == ["src/models.py", "src/app.py", "tests/test_app.py"]
    assert llm.budgets[0] == 2048
    assert llm.budgets[1:] == [4096, 4096, 4096]
    models_prompt = llm.users[2]
    assert "MODELS_BODY_SENTINEL" not in models_prompt
    assert "def __init__" in models_prompt or "class Item" in models_prompt
    for path, content in FILES.items():
        assert workspace_service.read_file("inc-several", path) == content.replace("\r\n", "\n")


def test_truncated_json_is_not_closed_into_a_plan():
    with pytest.raises(ValueError):
        parse_complete_json_object('{"path": "src/app.py", "content": "def answer():\\n    return 1')


def test_truncated_manifest_retries_with_a_shorter_prompt(monkeypatch):
    result, llm = _run(
        monkeypatch,
        "inc-manifest-retry",
        [_truncated("project"), _serve_files, _serve_files, _serve_files, _serve_files],
        coder_file_max_retries=1,
    )
    assert result["generation_status"] == "ok"
    assert llm.calls == 5
    assert "shorter" in llm.systems[1].lower() or "shorter" in llm.users[1]
    assert llm.budgets[0] == llm.budgets[1] == 2048


def test_truncated_file_retries_then_writes_the_complete_file(monkeypatch):
    manifest = _manifest(_spec("src/app.py"))
    content = "def answer() -> int:\n    return 1\n"
    result, llm = _run(
        monkeypatch,
        "inc-file-retry",
        [manifest, _truncated("src/app.py"), _file("src/app.py", content)],
        coder_file_max_retries=1,
    )
    assert result["generation_status"] == "ok"
    assert llm.calls == 3
    assert "shorter" in llm.users[2]
    assert workspace_service.read_file("inc-file-retry", "src/app.py") == content


def test_invalid_json_does_not_create_a_file(monkeypatch):
    manifest = _manifest(_spec("src/app.py"))
    result, llm = _run(
        monkeypatch,
        "inc-bad-json",
        [manifest, "{not json"],
        coder_file_max_retries=0,
    )
    assert result["generation_status"] == "failed"
    assert result["incomplete"] is True
    assert result["wrote_files"] is False
    assert llm.calls == 2
    assert "src/app.py" not in workspace_service.existing_files("inc-bad-json")
    assert any("json" in error.lower() for error in result["errors"])


def test_empty_file_content_is_rejected(monkeypatch):
    manifest = _manifest(_spec("src/app.py"))
    result, _llm = _run(
        monkeypatch,
        "inc-empty",
        [manifest, _file("src/app.py", "   \n")],
        coder_file_max_retries=0,
        max_syntax_repairs=0,
    )
    assert result["generation_status"] == "failed"
    assert result["wrote_files"] is False
    assert any("empty" in error.lower() for error in result["errors"])
    assert "src/app.py" not in workspace_service.existing_files("inc-empty")


def test_invalid_python_is_not_written_when_repair_is_exhausted(monkeypatch):
    manifest = _manifest(_spec("src/app.py"))
    result, llm = _run(
        monkeypatch,
        "inc-syntax",
        [manifest, _file("src/app.py", "def broken(:\n")],
        coder_file_max_retries=0,
        max_syntax_repairs=0,
    )
    assert result["generation_status"] == "failed"
    assert result["syntax_errors"]
    assert result["wrote_files"] is False
    assert llm.calls == 2
    assert "src/app.py" not in workspace_service.existing_files("inc-syntax")


def test_syntax_repair_uses_the_error_and_then_writes(monkeypatch):
    manifest = _manifest(_spec("src/app.py"))
    fixed = "def answer() -> int:\n    return 1\n"
    repair = json.dumps({"files": [{"path": "src/app.py", "content": fixed}]})
    result, llm = _run(
        monkeypatch,
        "inc-repair",
        [manifest, _file("src/app.py", "def broken(:\n"), repair],
        coder_file_max_retries=0,
        max_syntax_repairs=1,
    )
    assert result["repair_attempts"] == 1
    assert result["generation_status"] == "ok"
    assert "broken" in llm.users[-1]
    assert "syntax" in llm.users[-1].lower() or "line" in llm.users[-1].lower()
    assert workspace_service.read_file("inc-repair", "src/app.py") == fixed


def test_repeated_truncation_exhausts_file_retries(monkeypatch):
    manifest = _manifest(_spec("src/app.py"))
    result, llm = _run(
        monkeypatch,
        "inc-exhausted",
        [manifest, _truncated("src/app.py"), _truncated("src/app.py")],
        coder_file_max_retries=1,
    )
    assert llm.calls == 3
    assert result["generation_status"] == "failed"
    assert result["incomplete"] is True
    assert "src/app.py" in result["missing_required_files"]
    assert any("truncated" in error.lower() or "length" in error.lower() for error in result["errors"])
    assert "src/app.py" not in workspace_service.existing_files("inc-exhausted")


def test_valid_file_is_not_overwritten_by_invalid_output(monkeypatch):
    workspace_service.write_file("inc-keep", "src/app.py", "def answer() -> int:\n    return 7\n")
    manifest = _manifest(_spec("src/app.py"))
    result, _llm = _run(
        monkeypatch,
        "inc-keep",
        [manifest, _file("src/app.py", "def broken(:\n")],
        coder_file_max_retries=0,
        max_syntax_repairs=0,
    )
    assert result["generation_status"] == "failed"
    assert workspace_service.read_file("inc-keep", "src/app.py") == "def answer() -> int:\n    return 7\n"


def test_unsafe_paths_are_rejected(monkeypatch):
    manifest = _manifest(_spec("../secrets.txt"), _spec("src/app.py"))
    content = "def answer() -> int:\n    return 1\n"
    result, _llm = _run(
        monkeypatch,
        "inc-unsafe",
        [manifest, _file("src/app.py", content)],
        coder_file_max_retries=0,
    )
    assert result["generation_status"] == "failed"
    assert any("unsafe" in error.lower() for error in result["errors"])
    assert workspace_service.read_file("inc-unsafe", "src/app.py") == content
    assert ".." not in "".join(workspace_service.existing_files("inc-unsafe"))
    parent = workspace_service.project_dir("inc-unsafe").parent
    assert not (parent / "secrets.txt").exists()


def test_later_failure_keeps_the_valid_file_and_blocks_success(monkeypatch):
    manifest = _manifest(_spec("src/app.py"), _spec("tests/test_app.py", ["src/app.py"]))
    app = "def answer() -> int:\n    return 1\n"
    result, llm = _run(
        monkeypatch,
        "inc-partial",
        [manifest, _file("src/app.py", app), _truncated("tests/test_app.py"), _truncated("tests/test_app.py")],
        coder_file_max_retries=1,
    )
    assert llm.calls == 4
    assert workspace_service.read_file("inc-partial", "src/app.py") == app
    assert "tests/test_app.py" not in workspace_service.existing_files("inc-partial")
    assert "tests/test_app.py" in result["missing_required_files"]
    assert result["generation_status"] == "failed"
    assert result["incomplete"] is True
    assert result["wrote_files"] is True


def test_resume_keeps_saved_files_and_generates_only_the_missing_ones(monkeypatch):
    workspace_service.write_file("inc-resume", "src/app.py", "def answer() -> int:\n    return 1\n")
    manifest = _manifest(_spec("src/app.py"), _spec("tests/test_app.py", ["src/app.py"]))
    test_body = "def test_answer():\n    assert True\n"
    result, llm = _run(
        monkeypatch,
        "inc-resume",
        [manifest, _file("tests/test_app.py", test_body)],
        skip_to="coder",
        coder_file_max_retries=0,
    )
    assert llm.calls == 2
    requested = []
    for user in llm.users:
        try:
            requested.append(json.loads(user).get("path"))
        except json.JSONDecodeError:
            continue
    assert "src/app.py" not in requested
    assert "tests/test_app.py" in requested
    assert workspace_service.read_file("inc-resume", "src/app.py") == "def answer() -> int:\n    return 1\n"
    assert "def test_answer" in workspace_service.read_file("inc-resume", "tests/test_app.py")
    assert result["generation_status"] == "ok"


def test_rate_limit_retries_once_then_continues(monkeypatch):
    monkeypatch.setattr("app.agents.coder.time.sleep", lambda _seconds: None)
    limited = LLMCallError("rate_limit", "The model provider rate limit was reached.", retryable=True)
    app = "def answer() -> int:\n    return 1\n"
    result, llm = _run(
        monkeypatch,
        "inc-rate",
        [_manifest(_spec("src/app.py")), limited, _file("src/app.py", app)],
        coder_file_max_retries=1,
    )
    assert llm.calls == 3
    assert result["generation_status"] == "ok"
    assert workspace_service.read_file("inc-rate", "src/app.py") == app


def test_daily_quota_stops_generation_without_another_call(monkeypatch):
    class RateLimitError(Exception):
        status_code = 429

    quota = RateLimitError(
        "Error code: 429 - {'error': {'message': 'Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day'}}"
    )
    llm = _QueueLLM([quota, _file("src/app.py", "def answer() -> int:\n    return 1\n")])
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)
    with pytest.raises(LLMCallError) as caught:
        CoderAgent().run(
            {
                "user_request": "Build a module",
                "project_id": "inc-quota",
                "session_id": "incremental",
                "plan": {},
                "coder_file_max_retries": 2,
            }
        )
    assert caught.value.kind == "quota"
    assert caught.value.retryable is False
    assert llm.calls == 1


def test_authentication_and_timeout_are_not_retried(monkeypatch):
    auth = LLMCallError("authentication", "The model provider rejected the credentials.", retryable=False)
    with pytest.raises(LLMCallError) as auth_error:
        _run(monkeypatch, "inc-auth", [_manifest(_spec("src/app.py")), auth], coder_file_max_retries=2)
    assert auth_error.value.kind == "authentication"

    timeout = LLMCallError("timeout", "The model provider timed out.", retryable=False)
    llm = _QueueLLM([timeout])
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)
    with pytest.raises(LLMCallError) as timeout_error:
        CoderAgent().run(
            {
                "user_request": "Build a module",
                "project_id": "inc-timeout",
                "session_id": "incremental",
                "plan": {},
                "coder_file_max_retries": 2,
            }
        )
    assert timeout_error.value.kind == "timeout"
    assert llm.calls == 1


def test_failed_generation_cannot_pass_evaluation(monkeypatch):
    manifest = _manifest(_spec("src/app.py"), _spec("tests/test_app.py"))
    app = "def answer() -> int:\n    return 1\n"
    result, _llm = _run(
        monkeypatch,
        "inc-eval",
        [manifest, _file("src/app.py", app), _truncated("tests/test_app.py")],
        coder_file_max_retries=0,
    )
    assert result["generation_status"] == "failed"
    root = workspace_service.project_dir("inc-eval")
    workspace_service.write_file("inc-eval", "tests/test_app.py", "def test_answer():\n    assert True\n")
    workspace_service.write_file("inc-eval", "README.md", "# generated\n")
    evaluation = evaluation_harness.run(
        {
            "generated_files": ["src/app.py", "tests/test_app.py", "README.md"],
            "workspace": str(root),
            "plan": {"expected_output": "python tests"},
            "test_results": {
                "status": "PASS",
                "executed": True,
                "reached_execution": True,
                "failure_class": "passed",
                "tests_run": 1,
                "tests_passed": 1,
                "tests_failed": 0,
                "tests_errors": 0,
            },
            "review_results": {"status": "PASS", "issues": []},
            "generation_status": result["generation_status"],
            "missing_required_files": result["missing_required_files"],
        }
    )
    assert evaluation["status"] == "FAIL"
    assert any(item["name"] == "generation" and item["passed"] is False for item in evaluation["criteria"])


def test_manifest_failure_is_labeled_and_uses_the_manifest_budget(monkeypatch):
    result, llm = _run(
        monkeypatch,
        "inc-manifest-label",
        [_truncated("project")],
        coder_file_max_retries=0,
    )
    assert result["generation_mode"] == "incremental"
    assert result["generation_status"] == "failed"
    assert result["diagnostics"]["stage"] == "manifest"
    assert result["diagnostics"]["output_budget"] == 2048
    assert result["diagnostics"]["exception_type"] == "LLMCallError"
    assert llm.budgets == [2048]
    assert all(budget != 8192 for budget in llm.budgets)
    assert any("manifest" in error.lower() for error in result["errors"])
    assert "inc-manifest-label" == result["diagnostics"]["project_id"]


def test_file_failure_names_the_file_and_is_not_saved(monkeypatch):
    result, llm = _run(
        monkeypatch,
        "inc-file-label",
        [_manifest(_spec("src/app.py")), _truncated("src/app.py")],
        coder_file_max_retries=0,
    )
    assert result["diagnostics"]["stage"] == "file"
    assert result["diagnostics"]["target"] == "src/app.py"
    assert result["diagnostics"]["output_budget"] == 4096
    assert "src/app.py" in result["missing_required_files"]
    assert "src/app.py" not in workspace_service.existing_files("inc-file-label")
    assert any("src/app.py" in error for error in result["errors"])
    assert llm.systems[0].lower().count("manifest")
    assert "at most 3 essential files" not in " ".join(llm.systems).lower()
    assert all(budget in {2048, 4096} for budget in llm.budgets)


def test_cancellation_stops_before_the_next_file(monkeypatch):
    flags = {"stop": False}

    def should_stop() -> bool:
        return flags["stop"]

    def step(system: str, user: str):
        if "manifest" in system.lower():
            return _project_manifest(), {"source": "test", "finish_reason": "stop"}
        flags["stop"] = True
        path = json.loads(user)["path"]
        return _file(path, FILES[path]), {"source": "test", "finish_reason": "stop"}

    result, llm = _run(monkeypatch, "inc-stop", [step, step, step, step], should_stop=should_stop)
    assert result["stopped"] is True
    assert result["generation_status"] == "cancelled"
    assert llm.calls == 2
    assert "src/models.py" in workspace_service.existing_files("inc-stop")
    assert "src/app.py" not in workspace_service.existing_files("inc-stop")
    assert "tests/test_app.py" not in workspace_service.existing_files("inc-stop")


def test_coder_node_skips_the_tester_when_generation_fails(monkeypatch):
    from app.graph.nodes import coder_node
    from app.graph.orchestrator import _after_coder

    events: list[tuple[str, str]] = []

    monkeypatch.setattr("app.graph.nodes.persist_run", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.graph.nodes._save_output", lambda *args, **kwargs: None)

    async def capture(state, event, agent="system", payload=None, status=""):
        del state, agent, payload
        events.append((event, status))

    monkeypatch.setattr("app.graph.nodes.emit", capture)
    monkeypatch.setattr(
        "app.agents.coder.get_llm",
        lambda: _QueueLLM([_manifest(_spec("src/app.py")), _truncated("src/app.py")]),
    )
    import asyncio

    state = asyncio.run(
        coder_node(
            {
                "run_id": "run-incremental",
                "project_id": "node-incremental",
                "session_id": "incremental",
                "user_request": "Build a module",
                "plan": {"project_objective": "Build a module"},
                "iteration_count": 0,
                "coder_file_max_retries": 0,
            }
        )
    )
    assert state["coder_result"]["generation_mode"] == "incremental"
    assert state["coder_result"]["generation_status"] == "failed"
    assert state["status"] == "failed"
    assert state["coder_result"]["diagnostics"]["stage"] == "file"
    assert state["coder_result"]["diagnostics"]["target"] == "src/app.py"
    assert _after_coder(state) == "end"
    assert not any(event.startswith("tester") for event, _status in events)
    assert ("coder.completed", "FAILED") in events
    assert ("coder.completed", "COMPLETED") not in events


def test_stopped_incomplete_manifest_is_continued_once_and_not_treated_as_complete(monkeypatch):
    incomplete = '{"files":[{"path":"src/app.py","purpose":"application module","depends_on":[],"syntax_validation":true,"required":true'
    content = "def answer() -> int:\n    return 1\n"
    result, llm = _run(
        monkeypatch,
        "inc-continue-manifest",
        [incomplete, _manifest(_spec("src/app.py")), _file("src/app.py", content)],
        coder_file_max_retries=1,
    )
    assert llm.calls == 3
    assert "incomplete_manifest" in llm.users[1]
    assert "finish_reason" in llm.systems[1].lower()
    assert result["generation_status"] == "ok"
    assert workspace_service.read_file("inc-continue-manifest", "src/app.py") == content


def test_one_complete_manifest_beside_a_preamble_is_accepted(monkeypatch):
    prose = "Here is the manifest:\n" + _manifest(_spec("src/app.py"))
    content = "def answer() -> int:\n    return 1\n"
    result, llm = _run(
        monkeypatch,
        "inc-prose-manifest",
        [prose, _file("src/app.py", content)],
        coder_file_max_retries=0,
    )
    assert llm.calls == 2
    assert result["generation_status"] == "ok"
    assert workspace_service.read_file("inc-prose-manifest", "src/app.py") == content


def test_two_manifest_objects_are_not_extracted(monkeypatch):
    prose = _manifest(_spec("src/app.py")) + "\n" + _manifest(_spec("src/other.py"))
    result, llm = _run(monkeypatch, "inc-two-objects", [prose], coder_file_max_retries=0)
    assert llm.calls == 1
    assert result["generation_status"] == "failed"
    assert any("valid json" in error.lower() for error in result["errors"])
    assert "src/app.py" not in workspace_service.existing_files("inc-two-objects")


def test_invalid_manifest_retry_includes_the_rejected_text(monkeypatch):
    content = "def answer() -> int:\n    return 1\n"
    result, llm = _run(
        monkeypatch,
        "inc-invalid-retry",
        ["This is not json at all.", _manifest(_spec("src/app.py")), _file("src/app.py", content)],
        coder_file_max_retries=1,
    )
    assert "rejected_response" in llm.users[1]
    assert "This is not json at all." in llm.users[1]
    assert result["generation_status"] == "ok"


def test_malformed_manifest_json_fails_without_writing(monkeypatch):
    result, llm = _run(monkeypatch, "inc-malformed-manifest", ["{not json"], coder_file_max_retries=0)
    assert llm.calls == 1
    assert result["generation_status"] == "failed"
    assert any("valid json" in error.lower() for error in result["errors"])
    assert result["generated_files"] == []


def test_manifest_array_is_an_unexpected_shape(monkeypatch):
    result, _llm = _run(monkeypatch, "inc-array-manifest", ["[1, 2, 3]"], coder_file_max_retries=0)
    assert result["generation_status"] == "failed"
    assert result["incomplete"] is True
    assert any("json" in error.lower() for error in result["errors"])


def test_manifest_schema_rejects_embedded_source(monkeypatch):
    payload = json.dumps(
        {
            "files": [
                {
                    "path": "src/app.py",
                    "purpose": "application module",
                    "content": "print(1)\n",
                    "depends_on": [],
                    "syntax_validation": True,
                    "required": True,
                }
            ]
        }
    )
    result, llm = _run(monkeypatch, "inc-schema-manifest", [payload], coder_file_max_retries=0)
    assert llm.calls == 1
    assert result["generation_status"] == "failed"
    assert any("schema" in error.lower() for error in result["errors"])
    assert "src/app.py" not in workspace_service.existing_files("inc-schema-manifest")


def test_invalid_manifest_preserves_an_existing_file(monkeypatch):
    workspace_service.write_file("inc-preserve-manifest", "src/app.py", "def answer() -> int:\n    return 7\n")
    result, _llm = _run(monkeypatch, "inc-preserve-manifest", ["{not json"], coder_file_max_retries=0)
    assert result["generation_status"] == "failed"
    assert workspace_service.read_file("inc-preserve-manifest", "src/app.py") == "def answer() -> int:\n    return 7\n"


def test_required_file_exhausting_retries_stops_before_requesting_subsequent_files(monkeypatch):
    manifest = _manifest(
        _spec("app/models.py"),
        _spec("app/scoring.py", ["app/models.py"]),
        _spec("app/resources.py", ["app/models.py"]),
        _spec("app/main.py", ["app/models.py", "app/scoring.py", "app/resources.py"]),
        _spec("tests/test_scoring.py", ["app/scoring.py"]),
    )
    models_code = "class Incident:\n    pass\n"
    scoring_code = "def score() -> int:\n    return 1\n"
    result, llm = _run(
        monkeypatch,
        "inc-stop-on-required-fail",
        [
            manifest,
            _file("app/models.py", models_code),
            _file("app/scoring.py", scoring_code),
            _truncated("app/resources.py"),
            _truncated("app/resources.py"),
        ],
        coder_file_max_retries=1,
    )
    assert llm.calls == 5
    assert result["generation_status"] == "failed"
    assert result["incomplete"] is True
    assert set(workspace_service.existing_files("inc-stop-on-required-fail")) == {"app/models.py", "app/scoring.py"}
    assert "app/resources.py" in result["missing_required_files"]
    assert "app/main.py" in result["missing_required_files"]
    assert "tests/test_scoring.py" in result["missing_required_files"]


def test_cancellation_during_failed_file_attempt_does_not_retry(monkeypatch):
    flags = {"stop": False}

    def should_stop() -> bool:
        return flags["stop"]

    def fail_and_stop(_system: str, _user: str):
        flags["stop"] = True
        raise _truncated("src/app.py")

    result, llm = _run(
        monkeypatch,
        "inc-stop-on-retry",
        [_manifest(_spec("src/app.py")), fail_and_stop],
        coder_file_max_retries=2,
        should_stop=should_stop,
    )
    assert llm.calls == 2
    assert result["generation_status"] == "failed"


def test_openrouter_coder_reasoning_body_and_resume_manifest_fallback(monkeypatch):
    from app.agents.coder import _coder_reasoning_body

    assert _coder_reasoning_body("openrouter", attempt=1) == {
        "reasoning_mode": "effort",
        "reasoning": {"effort": "minimal"},
    }
    assert _coder_reasoning_body("openrouter", attempt=2, last_kind="truncated") == {
        "reasoning_mode": "max_tokens",
        "reasoning": {"max_tokens": 256},
    }
    assert _coder_reasoning_body("openai", attempt=1) is None

    workspace_service.write_file("inc-resume-manifest-fallback", "src/models.py", MODELS)
    bad_manifest = LLMCallError(
        "invalid_json",
        "Provider returned safety classifier output",
        usage={"finish_reason": "stop", "response_excerpt": "User Safety: safe", "response_fingerprint": "f1"},
        retryable=True,
    )
    bad_manifest_2 = LLMCallError(
        "invalid_json",
        "Provider returned truncated reasoning",
        usage={"finish_reason": "length", "response_length": 0, "reasoning_tokens": 2048, "response_fingerprint": "f2"},
        retryable=True,
    )
    result, llm = _run(
        monkeypatch,
        "inc-resume-manifest-fallback",
        [
            bad_manifest,
            bad_manifest_2,
            _file("src/app.py", APP),
            _file("tests/test_app.py", TEST),
        ],
        coder_file_max_retries=1,
        reexecution_target="coder",
    )
    assert result["generation_status"] == "ok"
    assert set(workspace_service.existing_files("inc-resume-manifest-fallback")) == {
        "src/models.py",
        "src/app.py",
        "tests/test_app.py",
    }
    assert any("recovered from approved plan files" in note for note in result.get("notes", []))


