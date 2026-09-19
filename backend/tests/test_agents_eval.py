from app.agents.planner import PlannerAgent
from app.agents.coder import CoderAgent
from app.agents.tester import TesterAgent
from app.agents.reviewer import ReviewerAgent
from app.evaluation.feedback import build_feedback, should_stop
from app.evaluation.harness import evaluation_harness
from app.graph.orchestrator import _after_eval, _after_memory, _after_tester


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
    assert result["demo_simulated"] is True


def test_tester_executes_pytest():
    project_id = "coder-test"
    CoderAgent().run({"user_request": "x", "project_id": project_id, "session_id": "s", "plan": {}})
    result = TesterAgent().run({"project_id": project_id, "session_id": "s"})
    assert result["executed"] is True
    assert result["tests_run"] >= 1
    assert result["status"] in {"PASS", "FAIL"}
    assert result.get("demo_simulated") is False


def test_reviewer_structured():
    project_id = "coder-test"
    review = ReviewerAgent().run(
        {
            "project_id": project_id,
            "session_id": "s",
            "plan": {"expected_output": "python"},
            "generated_files": ["src/records.py", "tests/test_records.py"],
            "test_results": {"status": "PASS", "errors": []},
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


def test_graph_routing():
    assert _after_memory({"skip_to": "coder"}) == "coder"
    assert _after_memory({"cancelled": True}) == "end"
    assert _after_tester({"test_results": {"status": "FAIL"}}) == "evaluation"
    assert _after_tester({"test_results": {"status": "PASS"}}) == "reviewer"
    assert _after_eval({"evaluation_result": {"status": "PASS"}}) == "pass"
    assert _after_eval({"evaluation_result": {"status": "FAIL"}, "iteration_count": 3, "max_iterations": 3}) == "end"
    assert _after_eval({"evaluation_result": {"status": "FAIL"}, "iteration_count": 1, "max_iterations": 3}) == "feedback"
