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
        files = context.get("generated_files") or []
        tree = workspace_service.list_tree(project_id)
        snippets: dict[str, str] = {}
        for rel in files[:12]:
            try:
                snippets[rel] = workspace_service.read_file(project_id, rel)[:1500]
            except Exception:
                continue
        llm = get_llm()
        payload = {
            "plan": plan,
            "test_results": {k: tests.get(k) for k in ("status", "tests_run", "tests_passed", "tests_failed", "errors")},
            "files": files,
            "tree": tree,
            "snippets": snippets,
        }
        raw, usage = llm.complete(REVIEWER_SYSTEM, json.dumps(payload, default=str)[:14000])
        try:
            review = parse_json_payload(raw)
        except ValueError:
            review = {
                "status": "FAIL" if tests.get("status") != "PASS" else "PASS",
                "code_quality": "Reviewer could not parse model JSON; used test status.",
                "issues": tests.get("errors") or [],
                "recommendations": [],
                "follows_plan": bool(files),
            }
        scenario = normalize_scenario(str(context.get("demo_scenario") or ""))
        forced = reviewer_override(scenario, int(context.get("iteration_count") or 0))
        if forced:
            review.update(forced)
        elif tests.get("status") != "PASS":
            review["status"] = "FAIL"
            issues = list(review.get("issues") or [])
            issues.append("Tests did not pass; reviewer cannot approve the implementation.")
            review["issues"] = issues
        if not files:
            review["status"] = "FAIL"
            review.setdefault("issues", []).append("No generated files to review.")
        review["usage"] = usage
        review["llm_provider"] = llm.name
        review["agent"] = self.name
        if llm.name == "demo" or scenario:
            review["demo_simulated"] = True
        review["demo_scenario"] = scenario
        self.memory.store_memory(
            f"Review {review.get('status')}: {review.get('issues')} {review.get('recommendations')}",
            project_id=project_id,
            session_id=session_id,
            agent=self.name,
            memory_type="review",
        )
        return review
