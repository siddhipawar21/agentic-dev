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
    assert plan.get("demo_simulated") is True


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
    assert "src/records.py" in on_disk
    assert "tests/test_records.py" in on_disk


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

        def complete(self, system, user):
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


def test_evaluation_requires_executed_passing_tests(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# x\n", encoding="utf-8")
    files = ["src/a.py", "tests/test_a.py", "README.md"]
    claimed = evaluation_harness.run(
        {
            "generated_files": files,
            "workspace": str(tmp_path),
            "plan": {"expected_output": "python tests"},
            "test_results": {"status": "PASS", "executed": False, "tests_run": 1, "tests_passed": 1, "tests_failed": 0},
            "review_results": {"status": "PASS", "issues": []},
        }
    )
    assert claimed["status"] == "FAIL"
    assert claimed["score"] is None
    executed = evaluation_harness.run(
        {
            "generated_files": files,
            "workspace": str(tmp_path),
            "plan": {"expected_output": "python tests"},
            "test_results": {"status": "PASS", "executed": True, "tests_run": 1, "tests_passed": 1, "tests_failed": 0},
            "review_results": {"status": "PASS", "issues": []},
        }
    )
    assert executed["status"] == "PASS"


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
