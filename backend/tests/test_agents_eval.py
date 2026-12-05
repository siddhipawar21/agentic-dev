import pytest

from app.agents.planner import PlannerAgent
from app.agents.coder import CoderAgent
from app.agents.tester import TesterAgent
from app.agents.reviewer import ReviewerAgent
from app.evaluation.feedback import build_feedback, should_stop
from app.evaluation.harness import evaluation_harness
from app.graph.orchestrator import _after_eval, _after_memory, _after_planner, _after_tester


def test_planner_returns_structure():
    plan = PlannerAgent().run(
        {
            "user_request": "Build a module for student records with tests",
            "project_id": "proj-demo",
            "session_id": "sess-1",
            "requirements": "CRUD",
        }
    )
    assert "project_goal" in plan
    assert isinstance(plan["tasks"], list)
    assert isinstance(plan["apis"], list)
    assert isinstance(plan["files"], list)
    assert "backend" in plan
    assert not str(plan["project_goal"]).startswith("{")
    assert plan.get("demo_simulated") is not True


def test_coder_writes_workspace(tmp_path, monkeypatch):
    coder = CoderAgent()
    result = coder.run(
        {
            "user_request": "Build student records",
            "project_id": "coder-test",
            "session_id": "s",
            "plan": {"expected_output": "python package"},
        }
    )
    assert result["generated_files"]
    assert result["wrote_files"] is True
    from app.services.workspace import workspace_service

    on_disk = workspace_service.existing_files("coder-test")
    assert "src/api.py" in on_disk
    assert "tests/test_api.py" in on_disk


def test_tester_executes_pytest():
    project_id = "coder-test"
    CoderAgent().run({"user_request": "x", "project_id": project_id, "session_id": "s", "plan": {}})
    result = TesterAgent().run({"project_id": project_id, "session_id": "s"})
    assert result["executed"] is True
    assert result["tests_run"] >= 1
    assert result["status"] in {"PASS", "FAIL"}
    assert result.get("demo_simulated") is False


def test_real_mode_coder_does_not_write_demo_fallback(monkeypatch):
    class FakeLLM:
        name = "openai"

        def complete(self, system, user, max_output_tokens=None):
            del system, user, max_output_tokens
            return "Here is code in prose, not JSON files.", {}

    monkeypatch.setattr("app.agents.coder.get_llm", lambda: FakeLLM())
    result = CoderAgent().run(
        {
            "user_request": "Build anything",
            "project_id": "real-no-fallback",
            "session_id": "s",
            "plan": {},
        }
    )
    assert result["wrote_files"] is False
    assert result["generated_files"] == []
    assert result["files_created"] == []
    from app.services.workspace import workspace_service

    assert workspace_service.existing_files("real-no-fallback") == []


def test_reviewer_structured():
    project_id = "coder-test"
    review = ReviewerAgent().run(
        {
            "project_id": project_id,
            "session_id": "s",
            "plan": {"expected_output": "python"},
            "generated_files": ["src/records.py", "tests/test_records.py"],
            "test_results": {"status": "PASS", "executed": True, "errors": []},
        }
    )
    assert review["status"] in {"PASS", "FAIL"}
    assert "issues" in review


def test_evaluation_and_feedback_routing():
    ctx = {
        "generated_files": ["src/records.py", "tests/test_records.py", "README.md"],
        "workspace": None,
        "plan": {"expected_output": "python tests"},
        "test_results": {"status": "FAIL", "executed": True, "tests_run": 2, "tests_passed": 1, "tests_failed": 1, "errors": ["x"]},
        "review_results": {"status": "FAIL", "issues": ["tests failed"]},
    }
    ev = evaluation_harness.run(ctx)
    assert ev["status"] == "FAIL"
    assert ev["score"] is None
    fb = build_feedback(ev, ctx["test_results"], ctx["review_results"])
    assert fb["reexecution_target"] == "coder"
    review_fb = build_feedback(
        {"status": "FAIL", "failures": ["Reviewer reported issues"], "feedback": []},
        {"status": "PASS"},
        {"status": "FAIL"},
        demo_scenario="reviewer_failure",
    )
    assert review_fb["reexecution_target"] == "reviewer"
    assert should_stop(3, 3, "FAIL", False) is True
    assert should_stop(1, 3, "PASS", False) is True
    assert should_stop(1, 3, "FAIL", True) is True


def test_workspace_root_follows_live_settings(tmp_path, monkeypatch):
    from app.config import get_settings
    from app.services.sandbox import SandboxError, assert_inside_workspace
    from app.services.workspace import workspace_service

    monkeypatch.setenv("GENERATED_PROJECTS_PATH", str(tmp_path / "live_ws"))
    get_settings.cache_clear()
    try:
        workspace_service.write_file("iso-1", "src/hello.py", "x = 1\n")
        assert (tmp_path / "live_ws" / "iso-1" / "src" / "hello.py").is_file()
        assert "src/hello.py" in workspace_service.existing_files("iso-1")
        with pytest.raises(SandboxError):
            assert_inside_workspace(tmp_path / "outside")
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_evaluation_requires_executed_passing_tests():
    from app.services.workspace import workspace_service

    project_id = "eval-executed-check"
    workspace_service.remove_project_dir(project_id)
    workspace_service.write_file(project_id, "src/a.py", "x = 1\n")
    workspace_service.write_file(project_id, "tests/test_a.py", "def test_ok():\n    assert True\n")
    workspace_service.write_file(project_id, "README.md", "# x\n")
    root = workspace_service.project_dir(project_id)
    files = ["src/a.py", "tests/test_a.py", "README.md"]
    claimed = evaluation_harness.run(
        {
            "generated_files": files,
            "workspace": str(root),
            "plan": {"expected_output": "python tests"},
            "test_results": {"status": "PASS", "executed": False, "tests_run": 1, "tests_passed": 1, "tests_failed": 0},
            "review_results": {"status": "PASS", "issues": []},
        }
    )
    assert claimed["status"] == "FAIL"
    assert claimed["score"] is None
    claimed_by_name = {item["name"]: item for item in claimed["criteria"]}
    assert claimed_by_name["precheck"]["passed"] is True
    assert claimed_by_name["tests"]["passed"] is False
    assert claimed_by_name["tests"]["check_status"] == "unexecuted"

    executed = evaluation_harness.run(
        {
            "generated_files": files,
            "workspace": str(root),
            "plan": {"expected_output": "python tests"},
            "test_results": {"status": "PASS", "executed": True, "tests_run": 1, "tests_passed": 1, "tests_failed": 0},
            "review_results": {"status": "PASS", "issues": []},
        }
    )
    assert executed["status"] == "PASS"
    executed_by_name = {item["name"]: item for item in executed["criteria"]}
    assert executed_by_name["precheck"]["passed"] is True
    assert executed_by_name["tests"]["passed"] is True


def test_evaluation_precheck_rejects_workspace_outside_sandbox_boundary(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# x\n", encoding="utf-8")
    files = ["src/a.py", "tests/test_a.py", "README.md"]
    outside = evaluation_harness.run(
        {
            "generated_files": files,
            "workspace": str(tmp_path),
            "plan": {"expected_output": "python tests"},
            "test_results": {"status": "PASS", "executed": True, "tests_run": 1, "tests_passed": 1, "tests_failed": 0},
            "review_results": {"status": "PASS", "issues": []},
        }
    )
    assert outside["status"] == "FAIL"
    precheck = next(item for item in outside["criteria"] if item["name"] == "precheck")
    assert precheck["passed"] is False
    assert precheck["failure_class"] == "infrastructure"
    assert any("outside the generated-projects workspace" in err for err in precheck["errors"])


def test_skipped_reviewer_does_not_hide_the_test_failure(tmp_path):
    failed = evaluation_harness.run(
        {
            "generated_files": ["src/app.py", "tests/test_app.py", "README.md"],
            "workspace": str(tmp_path),
            "plan": {"expected_output": "python tests"},
            "test_results": {
                "status": "FAIL",
                "executed": True,
                "reached_execution": False,
                "failure_class": "missing_dependency",
                "tests_run": 0,
                "tests_passed": 0,
                "tests_failed": 0,
                "errors": ["pytest exited with status 2 (missing_dependency).", "ModuleNotFoundError: No module named 'fintrack'"],
            },
            "review_results": {},
        }
    )
    assert failed["status"] == "FAIL"
    assert "Tests missing dependency" in failed["failures"]
    assert "Reviewer did not run" not in failed["failures"]
    review = next(item for item in failed["criteria"] if item["name"] == "review")
    assert review["check_status"] == "skipped"
    assert review["passed"] is True


def test_graph_routing():
    assert _after_memory({"skip_to": "coder"}) == "coder"
    assert _after_memory({"cancelled": True}) == "end"
    assert _after_planner({"plan_approved": False}) == "await_approval"
    assert _after_planner({"plan_approved": True}) == "coder"
    assert _after_planner({"cancelled": True}) == "end"
    assert _after_tester({"test_results": {"status": "FAIL"}}) == "evaluation"
    assert _after_tester({"test_results": {"status": "PASS"}}) == "reviewer"
    assert _after_eval({"evaluation_result": {"status": "PASS"}}) == "pass"
    assert _after_eval({"evaluation_result": {"status": "FAIL"}, "iteration_count": 3, "max_iterations": 3}) == "end"
    assert _after_eval({"evaluation_result": {"status": "FAIL"}, "iteration_count": 1, "max_iterations": 3}) == "feedback"
    assert _after_eval({
        "evaluation_result": {"status": "FAIL", "failures": ["Reviewer did not run"], "feedback": []},
        "iteration_count": 1,
        "max_iterations": 3,
    }) == "end"
    assert _after_eval({
        "evaluation_result": {"status": "FAIL", "failures": ["Tests missing dependency"], "feedback": ["ModuleNotFoundError: No module named 'fintrack'"]},
        "iteration_count": 1,
        "max_iterations": 3,
    }) == "feedback"
    assert _after_eval({
        "evaluation_result": {"status": "FAIL", "failures": ["Tests missing dependency"]},
        "test_results": {"status": "FAIL", "failure_class": "missing_dependency"},
        "iteration_count": 1,
        "max_iterations": 3,
    }) == "end"
    assert _after_eval({
        "evaluation_result": {"status": "FAIL", "failures": ["Tests import error"]},
        "test_results": {"status": "FAIL", "failure_class": "import_error"},
        "iteration_count": 1,
        "max_iterations": 3,
    }) == "feedback"
    assert _after_eval({
        "evaluation_result": {"status": "FAIL", "failures": ["Tests missing dependency"]},
        "iteration_count": 2,
        "max_iterations": 3,
        "identical_failure_count": 2,
    }) == "end"


def test_end_to_end_automatic_repair_of_missing_local_module(monkeypatch):
    """End-to-end regression test through the real LangGraph orchestrator.

    Uses a deterministic scripted LLM only for model completions while executing
    real CoderAgent file writes, real TesterAgent pytest subprocess runs, real
    PrecheckEvaluator + EvaluationHarness checks, real feedback routing, and
    real retry/retest verification inside the sandbox-approved workspace.
    """
    import asyncio
    import json
    import uuid
    from app.graph.orchestrator import orchestrator
    from app.models.db import DevSession, Project, WorkflowRun, get_db

    project_id = f"e2e-repair-{uuid.uuid4().hex[:8]}"
    session_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())

    db = get_db()
    try:
        db.add(Project(id=project_id, name="E2E Repair", description="Missing module repair test"))
        db.add(DevSession(id=session_id, project_id=project_id, user_request="Build an order total calculator"))
        db.add(
            WorkflowRun(
                id=run_id,
                project_id=project_id,
                session_id=session_id,
                status="running",
                phase="CODING",
                max_iterations=3,
            )
        )
        db.commit()
    finally:
        db.close()

    coder_prompts: list[dict] = []
    tester_runs: list[dict] = []

    real_tester_run = TesterAgent.run

    def tracked_tester_run(self, context):
        res = real_tester_run(self, context)
        tester_runs.append(res)
        return res

    monkeypatch.setattr(TesterAgent, "run", tracked_tester_run)

    class _DeterministicRepairLLM:
        name = "scripted-mock"

        def complete(self, system: str, user: str, max_output_tokens: int | None = None) -> tuple[str, dict]:
            del max_output_tokens
            sys_lower = system.lower()
            payload = json.loads(user)
            if "code reviewer" in sys_lower or "snippets" in payload:
                return (
                    json.dumps(
                        {
                            "status": "PASS",
                            "code_quality": "Clean modular implementation.",
                            "issues": [],
                            "recommendations": [],
                            "follows_plan": True,
                        }
                    ),
                    {"source": "mock", "finish_reason": "stop"},
                )

            coder_prompts.append(payload)
            feedback = payload.get("feedback")
            is_repair = bool(feedback)

            if "manifest" in sys_lower:
                if not is_repair:
                    # Iteration 1: deliberately omit src/helpers.py while src/app.py imports it
                    return (
                        json.dumps(
                            {
                                "files": [
                                    {
                                        "path": "src/__init__.py",
                                        "purpose": "Package marker",
                                        "depends_on": [],
                                        "syntax_validation": True,
                                        "required": True,
                                    },
                                    {
                                        "path": "src/app.py",
                                        "purpose": "Order total entrypoint importing src.helpers",
                                        "depends_on": ["src/__init__.py"],
                                        "syntax_validation": True,
                                        "required": True,
                                    },
                                    {
                                        "path": "tests/test_app.py",
                                        "purpose": "Unit tests for order_total",
                                        "depends_on": ["src/app.py"],
                                        "syntax_validation": True,
                                        "required": True,
                                    },
                                    {
                                        "path": "README.md",
                                        "purpose": "Project documentation",
                                        "depends_on": [],
                                        "syntax_validation": False,
                                        "required": True,
                                    },
                                ]
                            }
                        ),
                        {"source": "mock", "finish_reason": "stop"},
                    )
                # Iteration 2 (Repair): supply the missing src/helpers.py and update src/app.py
                return (
                    json.dumps(
                        {
                            "files": [
                                {
                                    "path": "src/helpers.py",
                                    "purpose": "Helper module providing compute_total",
                                    "depends_on": [],
                                    "syntax_validation": True,
                                    "required": True,
                                },
                                {
                                    "path": "src/app.py",
                                    "purpose": "Order total entrypoint using src.helpers",
                                    "depends_on": ["src/helpers.py"],
                                    "syntax_validation": True,
                                    "required": True,
                                },
                            ]
                        }
                    ),
                    {"source": "mock", "finish_reason": "stop"},
                )

            target_path = payload.get("path")
            file_bodies = {
                "src/__init__.py": "",
                "src/helpers.py": "def compute_total(items: list[int]) -> int:\n    return sum(items)\n",
                "src/app.py": (
                    "from src.helpers import compute_total\n\n"
                    "def order_total(items: list[int]) -> int:\n"
                    "    return compute_total(items)\n"
                ),
                "tests/test_app.py": (
                    "from src.app import order_total\n\n"
                    "def test_order_total():\n"
                    "    assert order_total([2, 3, 5]) == 10\n"
                ),
                "README.md": "# Order Total\n",
            }
            return (
                json.dumps({"path": target_path, "content": file_bodies[target_path], "complete": True}),
                {"source": "mock", "finish_reason": "stop"},
            )

    llm = _DeterministicRepairLLM()
    monkeypatch.setattr("app.agents.coder.get_llm", lambda: llm)
    monkeypatch.setattr("app.agents.reviewer.get_llm", lambda: llm)

    final_state = asyncio.run(
        orchestrator.ainvoke(
            {
                "run_id": run_id,
                "project_id": project_id,
                "session_id": session_id,
                "user_request": "Build an order total calculator",
                "plan": {
                    "project_goal": "Order total calculator",
                    "expected_output": "python tests",
                    "files": ["src/app.py", "src/helpers.py", "tests/test_app.py", "README.md"],
                },
                "plan_approved": True,
                "skip_to": "coder",
                "iteration_count": 0,
                "max_iterations": 3,
                "status": "running",
            }
        )
    )

    # 1. Verify Tester ran twice: Iteration 1 failed with import_error, Iteration 2 passed
    assert len(tester_runs) == 2
    first_test, second_test = tester_runs[0], tester_runs[1]
    assert first_test["status"] == "FAIL"
    assert first_test["executed"] is True
    assert first_test["failure_class"] == "import_error"
    assert "No module named 'src.helpers'" in first_test["log"]
    assert "src/app.py" in first_test["affected_files"]

    assert second_test["status"] == "PASS"
    assert second_test["executed"] is True
    assert second_test["reached_execution"] is True
    assert second_test["tests_run"] == 1
    assert second_test["tests_passed"] == 1
    assert second_test["failure_class"] == "passed"

    # 2. Verify actionable traceback and affected files reached the Coder during repair
    repair_prompts = [p for p in coder_prompts if p.get("feedback")]
    assert len(repair_prompts) >= 2  # repair manifest prompt + repair file prompts
    manifest_fb = repair_prompts[0]["feedback"]
    assert isinstance(manifest_fb, dict)
    assert manifest_fb["failure_class"] == "import_error"
    assert manifest_fb["category"] == "application_code"
    assert "src/app.py" in manifest_fb["affected_files"]
    assert "No module named 'src.helpers'" in manifest_fb["traceback"]
    app_repair_prompt = next(p for p in repair_prompts if p.get("path") == "src/app.py")
    assert "from src.helpers import compute_total" in app_repair_prompt.get("current_content", "")

    # 3. Verify final state reports success only after retested pass
    assert final_state["status"] == "evaluation_passed"
    assert final_state["iteration_count"] == 2
    assert final_state["evaluation_result"]["status"] == "PASS"
    assert final_state["final_output"]["success"] is True
    assert len(final_state["repair_history"]) == 1
    assert final_state["repair_history"][0]["failure_class"] == "import_error"
    assert final_state["repair_history"][0]["target"] == "coder"
    assert "src/app.py" in final_state["repair_history"][0]["affected_files"]

