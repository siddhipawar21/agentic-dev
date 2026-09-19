from __future__ import annotations

import json
from typing import Any

from app.agents.base import BaseAgent
from app.agents.llm import REVIEWER_SYSTEM, get_llm, parse_json_payload
from app.graph.scenarios import normalize_scenario, reviewer_override
from app.services.workspace import workspace_service


class ReviewerAgent(BaseAgent):
    name = "reviewer"

    def run(self, context: dict[str, Any]) -> dict[str, Any]:
        project_id = context["project_id"]
        session_id = context.get("session_id", "")
        plan = context.get("plan") or {}
        tests = context.get("test_results") or {}
        tree = workspace_service.list_tree(project_id)
        on_disk = workspace_service.existing_files(project_id)
        snippets: dict[str, str] = {}
        for rel in on_disk[:20]:
            try:
                snippets[rel] = workspace_service.read_file(project_id, rel)[:2000]
            except Exception:
                continue
        llm = get_llm()
        payload = {
            "plan": plan,
            "original_request": context.get("user_request", ""),
            "test_results": {
                k: tests.get(k)
                for k in ("status", "tests_run", "tests_passed", "tests_failed", "errors", "executed", "log")
            },
            "files_on_disk": on_disk,
            "tree": tree,
            "snippets": snippets,
        }
        raw, usage = llm.complete(REVIEWER_SYSTEM, json.dumps(payload, default=str)[:16000])
        try:
            review = parse_json_payload(raw)
        except ValueError:
            review = {
                "status": "FAIL",
                "code_quality": "Reviewer could not parse model JSON.",
                "issues": ["Unstructured reviewer output"],
                "recommendations": [],
                "follows_plan": False,
            }
        scenario = normalize_scenario(str(context.get("demo_scenario") or ""))
        forced = reviewer_override(scenario, int(context.get("iteration_count") or 0))
        if forced:
            review.update(forced)
        if not on_disk:
            review["status"] = "FAIL"
            review.setdefault("issues", []).append("No generated files exist on disk to review.")
        if tests.get("executed") is not True or tests.get("status") != "PASS":
            review["status"] = "FAIL"
            issues = list(review.get("issues") or [])
            issues.append("Cannot approve: tests were not executed and passed.")
            review["issues"] = issues
            if tests.get("log"):
                review.setdefault("recommendations", []).append("See pytest log from the Tester Agent.")
        review["usage"] = usage
        review["llm_provider"] = llm.name
        review["agent"] = self.name
        review["reviewed_files"] = on_disk
        review["files_inspected"] = list(snippets.keys())
        if llm.name == "demo" or scenario:
            review["demo_simulated"] = True
        review["demo_scenario"] = scenario
        self.memory.store_memory(
            f"Review {review.get('status')}: inspected={on_disk} issues={review.get('issues')}",
            project_id=project_id,
            session_id=session_id,
            agent=self.name,
            memory_type="review",
        )
        return review
