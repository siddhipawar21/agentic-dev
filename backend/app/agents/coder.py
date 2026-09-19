from __future__ import annotations

import json
from typing import Any

from app.agents.base import BaseAgent
from app.agents.llm import CODER_SYSTEM, get_llm, parse_json_payload, demo_coder_files
from app.graph.scenarios import coder_files_for_scenario, normalize_scenario
from app.runtime.detect import detect_app_type
from app.services.git_svc import git_service
from app.services.workspace import workspace_service


def _normalize_files(raw: Any) -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path") or item.get("filename") or "").strip()
            content = item.get("content")
            if path and content is not None:
                files.append({"path": path, "content": str(content)})
    elif isinstance(raw, dict):
        for path, content in raw.items():
            if path and content is not None:
                files.append({"path": str(path), "content": str(content)})
    return files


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
            "test_results": {
                k: (context.get("test_results") or {}).get(k)
                for k in ("status", "tests_run", "tests_failed", "errors", "log")
            },
            "retrieved_memory": memory,
        }
        files: list[dict[str, str]] = []
        notes: list[str] = []
        usage: dict[str, Any] = {}
        scenario = normalize_scenario(str(context.get("demo_scenario") or ""))
        iteration = int(context.get("iteration_count") or 0)
        real_mode = llm.name != "demo" and not scenario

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
            raw, usage = llm.complete(CODER_SYSTEM, json.dumps(payload, default=str)[:20000])
            try:
                parsed = parse_json_payload(raw)
                files = _normalize_files(parsed.get("files"))
                notes = parsed.get("notes") or []
            except ValueError:
                files = []
                notes = ["Coder did not return valid JSON file payloads. No demo fallback is used in Real Mode."]
                usage = {**usage, "parse_error": True}

        written: list[str] = []
        modified: list[str] = []
        errors: list[str] = []
        before = set(workspace_service.existing_files(project_id))
        for item in files:
            rel = str(item.get("path", "")).strip()
            content = str(item.get("content", ""))
            if not rel:
                continue
            try:
                path = workspace_service.write_file(project_id, rel, content)
                written.append(path)
                if rel in before:
                    modified.append(rel)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{rel}: {exc}")

        on_disk = workspace_service.existing_files(project_id)
        verified = [p for p in written if p in on_disk]
        missing = [p for p in written if p not in on_disk]
        if missing:
            errors.extend(f"{p}: not found on disk after write" for p in missing)

        project_dir = workspace_service.project_dir(project_id)
        try:
            git_service.ensure_repo(project_dir)
            git_service.commit_all(project_dir, "coder: generated implementation")
        except Exception:
            pass

        created = bool(verified)
        detected = detect_app_type(project_dir) if created else {}
        app_type = str(detected.get("app_type") or "unknown")
        result = {
            "agent": self.name,
            "generated_files": verified,
            "files_on_disk": on_disk,
            "files_created": verified,
            "files_modified": modified,
            "project_path": str(project_dir) if created else "",
            "workspace": str(project_dir) if created else "",
            "entrypoint": detected.get("entry") or ("src.api:app" if "src/api.py" in on_disk else ""),
            "run_command": "python -m uvicorn src.api:app --host 127.0.0.1 --port <assigned>",
            "test_command": "python -m pytest tests -q",
            "project_type": app_type,
            "wrote_files": created,
            "errors": errors,
            "notes": notes,
            "usage": usage,
            "llm_provider": llm.name,
            "demo_simulated": bool(scenario) or llm.name == "demo",
            "demo_scenario": scenario,
            "real_mode": real_mode,
        }
        self.memory.store_memory(
            f"Coder wrote files: {verified}. On disk: {on_disk}. Errors: {errors}",
            project_id=project_id,
            session_id=session_id,
            agent=self.name,
            memory_type="code",
        )
        return result
