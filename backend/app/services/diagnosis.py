from __future__ import annotations

import re
from typing import Any

from app.models.db import AgentOutput, EvaluationResult, get_db
from app.services.workflow import get_run, run_events
from sqlalchemy import select

_HTTP = re.compile(r"HTTP[ _]?(?P<code>\d{3})", re.I)
_PATH = re.compile(r"(POST|GET|PUT|PATCH|DELETE)\s+(/[A-Za-z0-9_\-/{}.]*)")
_FIELD = re.compile(r"['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]")


def diagnose_run(run_id: str) -> dict[str, Any]:
    run = get_run(run_id)
    if not run:
        return {"available": False, "detail": "Run not found."}

    db = get_db()
    try:
        outputs = list(db.scalars(select(AgentOutput).where(AgentOutput.run_id == run_id)))
        evals = list(db.scalars(select(EvaluationResult).where(EvaluationResult.run_id == run_id)))
    finally:
        db.close()

    tester = next((o.output for o in reversed(outputs) if o.agent == "tester"), {}) or {}
    reviewer = next((o.output for o in reversed(outputs) if o.agent == "reviewer"), {}) or {}
    coder = next((o.output for o in reversed(outputs) if o.agent == "coder"), {}) or {}
    latest_eval = evals[-1] if evals else None
    log = str(tester.get("log") or tester.get("log_excerpt") or "")
    events = run_events(run_id, limit=80)
    failed_event = next((e for e in reversed(events) if str(e.status).upper() in {"FAILED", "FAIL"}), None)

    stage = (run.phase or run.status or "UNKNOWN").upper()
    agent = failed_event.agent if failed_event else _agent_for_phase(stage)
    actual_error = (run.error_message or "").strip() or str(tester.get("errors") or "") or str((latest_eval.failures if latest_eval else []) or "")
    if not actual_error:
        actual_error = "No error payload is stored for this run."

    cause, suggestions = _infer_cause(log + " " + actual_error, tester, reviewer, latest_eval)
    files = list(coder.get("files_created") or coder.get("files") or [])
    if isinstance(files, list) and files and isinstance(files[0], dict):
        files = [str(f.get("path")) for f in files if f.get("path")]

    failed = (
        run.status in {"failed", "cancelled"}
        or str(tester.get("status")).upper() in {"FAIL", "FAILED"}
        or (latest_eval and latest_eval.status == "FAIL")
        or str(reviewer.get("status")).upper() == "FAIL"
    )

    return {
        "available": True,
        "failed": bool(failed),
        "run_id": run.id,
        "project_id": run.project_id,
        "stage": stage,
        "agent": agent,
        "status": run.status,
        "actual_error": actual_error[:4000],
        "logs": log[-6000:] if log else "",
        "test_status": tester.get("status"),
        "tests_failed": tester.get("tests_failed"),
        "review_status": reviewer.get("status"),
        "evaluation_status": latest_eval.status if latest_eval else None,
        "evaluation_failures": list(latest_eval.failures) if latest_eval else [],
        "affected_files": files[:40],
        "likely_cause": cause,
        "recommended_solutions": suggestions,
        "next_steps": [
            "Review the stored tester log and evaluation failures.",
            "Apply a targeted fix or edit the generated files.",
            "Retry the failed stage without restarting the entire workflow unless the plan itself is wrong.",
        ],
        "fabricated": False,
    }


def grounded_assistant_reply(message: str, facts: list[str], diagnosis: dict[str, Any] | None) -> str:
    lower = message.lower()
    lines: list[str] = []
    if diagnosis and diagnosis.get("failed"):
        lines.append(f"{diagnosis.get('agent', 'agent').upper()} · {diagnosis.get('stage')}")
        lines.append(diagnosis.get("actual_error") or "")
        if diagnosis.get("likely_cause"):
            lines.append(f"Cause: {diagnosis['likely_cause']}")
        for i, fix in enumerate(diagnosis.get("recommended_solutions") or [], 1):
            lines.append(f"{i}. {fix}")
    if "another way" in lower or "safer" in lower:
        lines.append("Safer alternative: keep the current contract, update the failing test or payload, then re-run Tester only.")
    if "why" in lower:
        relevant = [f for f in facts if any(k in f.lower() for k in ("fail", "error", "test", "review", "evaluation"))]
        lines.extend(relevant[:8] or ["No stored failure facts are available."])
    if not lines:
        lines = facts[:12] or ["No stored workflow facts are available yet."]
    return "\n".join(str(x) for x in lines if x).strip()


def _agent_for_phase(phase: str) -> str:
    p = phase.upper()
    if "TEST" in p:
        return "tester"
    if "REVIEW" in p:
        return "reviewer"
    if "EVAL" in p:
        return "evaluation"
    if "CODE" in p:
        return "coder"
    if "PLAN" in p:
        return "planner"
    if "PREVIEW" in p:
        return "preview"
    return "system"


def _infer_cause(blob: str, tester: dict[str, Any], reviewer: dict[str, Any], latest_eval: Any) -> tuple[str, list[str]]:
    text = blob.lower()
    http = _HTTP.search(blob)
    path = _PATH.search(blob)
    suggestions: list[str] = []
    cause = "The stored logs do not contain enough detail to name a root cause."

    if http and path:
        cause = f"{path.group(1)} {path.group(2)} returned HTTP {http.group('code')}."
        if http.group("code") == "422" and "email" in text:
            cause += " A request model requires email, but a payload omitted it."
            suggestions = [
                "Make email optional on the request model.",
                "Update the generated test payload to include a valid email.",
                "Align Pydantic validation with the documented API contract.",
            ]
        elif http.group("code") in {"400", "422"}:
            suggestions = ["Inspect the request schema and the failing payload in the tester log.", "Fix validation or the test fixture, then retry Tester."]
        elif http.group("code") == "404":
            suggestions = ["Confirm the route exists in the generated API.", "Update tests to the actual path from the approved plan."]
        elif http.group("code") == "500":
            suggestions = ["Read the process traceback in the tester/preview logs.", "Fix the handler, then retry Tester."]
    elif "assertionerror" in text or str(tester.get("status")).upper() in {"FAIL", "FAILED"}:
        cause = "Tester executed pytest and recorded a failure. See the log excerpt."
        suggestions = ["Open the failing test in generated files.", "Apply a targeted fix, then retry Tester."]
    elif latest_eval and latest_eval.status == "FAIL":
        fails = "; ".join(str(x) for x in (latest_eval.failures or [])[:4])
        cause = fails or "Evaluation recorded FAIL using the real harness."
        suggestions = ["Address the listed evaluation failures.", "Re-run evaluation after the fix."]
    elif str(reviewer.get("status")).upper() == "FAIL":
        issues = reviewer.get("issues") or []
        cause = "Reviewer rejected the generated workspace: " + "; ".join(str(x) for x in issues[:3])
        suggestions = ["Fix the listed review issues.", "Re-run Reviewer."]
    elif "llm" in text or "not configured" in text:
        cause = "The LLM provider is not configured, so planning/coding cannot run as a live model."
        suggestions = ["Set OPENAI_API_KEY on the server.", "Keep DEMO_MODE=false so results stay labeled honestly."]

    if not suggestions:
        suggestions = ["Inspect logs for this run.", "Retry the failed stage after a real code change."]
    return cause, suggestions
