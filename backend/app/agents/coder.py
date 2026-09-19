from __future__ import annotations

import json
from typing import Any

from app.agents.base import BaseAgent
from app.agents.llm import CODER_SYSTEM, get_llm, parse_json_payload, demo_coder_files
from app.graph.scenarios import coder_files_for_scenario, normalize_scenario
from app.services.git_svc import git_service
from app.services.workspace import workspace_service


class CoderAgent(BaseAgent):
    name = "coder"

    def run(self, context: dict[str, Any]) -> dict[str, Any]:
        project_id = context["project_id"]
        session_id = context.get("session_id", "")
        plan = context.get("plan") or {}
        request = context.get("user_request", "")
        feedback = context.get("feedback")
        memory = self.relevant_memory(project_id, request, session_id)
        llm = get_llm()
        payload = {
            "user_request": request,
            "plan": plan,
            "feedback": feedback,
            "retrieved_memory": memory,
        }
        files: list[dict[str, str]] = []
        notes: list[str] = []
        usage: dict[str, Any] = {}
        scenario = normalize_scenario(str(context.get("demo_scenario") or ""))
        iteration = int(context.get("iteration_count") or 0)
        if scenario:
            generated = coder_files_for_scenario(scenario, iteration, request)
            files = generated["files"]
            notes = generated.get("notes") or []
            usage = {"source": "DEMO / SIMULATED", "demo_scenario": scenario, "iteration": iteration}
        elif llm.name == "demo":
            generated = demo_coder_files(request)
            files = generated["files"]
            notes = generated.get("notes") or []
            usage = {"source": "DEMO / SIMULATED"}
        else:
            raw, usage = llm.complete(CODER_SYSTEM, json.dumps(payload, default=str)[:16000])
            try:
                parsed = parse_json_payload(raw)
                files = parsed.get("files") or []
                notes = parsed.get("notes") or []
            except ValueError:
                generated = demo_coder_files(request)
                files = generated["files"]
                notes = ["Coder JSON parse failed; wrote constrained fallback files."]
                usage = {**usage, "fallback": True}

        written: list[str] = []
        errors: list[str] = []
        for item in files:
            rel = str(item.get("path", "")).strip()
            content = str(item.get("content", ""))
            if not rel:
                continue
            try:
                written.append(workspace_service.write_file(project_id, rel, content))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{rel}: {exc}")

        project_dir = workspace_service.project_dir(project_id)
        try:
            git_service.ensure_repo(project_dir)
            git_service.commit_all(project_dir, "coder: generated implementation")
        except Exception:
            pass

        result = {
            "agent": self.name,
            "generated_files": written,
            "errors": errors,
            "notes": notes,
            "usage": usage,
            "llm_provider": llm.name,
            "workspace": str(project_dir),
            "demo_simulated": bool(scenario) or llm.name == "demo",
            "demo_scenario": scenario,
        }
        self.memory.store_memory(
            f"Coder wrote files: {written}. Notes: {notes}. Errors: {errors}",
            project_id=project_id,
            session_id=session_id,
            agent=self.name,
            memory_type="code",
        )
        return result
