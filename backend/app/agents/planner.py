from __future__ import annotations

import json
from typing import Any

from app.agents.base import BaseAgent
from app.agents.llm import PLANNER_SYSTEM, get_llm, parse_json_payload
from app.graph.scenarios import annotate_plan_with_memory


class PlannerAgent(BaseAgent):
    name = "planner"

    def run(self, context: dict[str, Any]) -> dict[str, Any]:
        request = context.get("user_request", "")
        project_id = context.get("project_id", "")
        session_id = context.get("session_id", "")
        feedback = context.get("feedback")
        memory = self.relevant_memory(project_id, request, session_id)
        user = {
            "user_request": request,
            "requirements": context.get("requirements", ""),
            "technology_preferences": context.get("technology_preferences", ""),
            "evaluation_criteria": context.get("evaluation_criteria", ""),
            "retrieved_memory": memory,
            "feedback": feedback,
        }
        llm = get_llm()
        raw, usage = llm.complete(PLANNER_SYSTEM, json.dumps(user, default=str)[:12000])
        try:
            plan = parse_json_payload(raw)
        except ValueError:
            plan = {
                "project_goal": request[:300],
                "requirements": [request],
                "tasks": [],
                "dependencies": [],
                "technical_notes": ["Planner JSON parse failed; using fallback structure."],
                "expected_output": "Working software with tests",
                "parse_error": True,
            }
        plan["agent"] = self.name
        plan["usage"] = usage
        plan["llm_provider"] = llm.name
        if llm.name == "demo" or context.get("demo_scenario"):
            plan["demo_simulated"] = True
        plan = annotate_plan_with_memory(plan, memory)
        plan["demo_scenario"] = context.get("demo_scenario") or ""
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
