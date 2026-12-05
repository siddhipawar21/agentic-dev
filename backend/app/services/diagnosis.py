from __future__ import annotations

import re
from typing import Any

from app.agents.llm import resolve_stage_route
from app.models.db import AgentOutput, EvaluationResult, get_db
from app.services.sandbox import classify_pytest_result
from app.services.serpapi_service import serpapi_service
from app.services.workflow import get_run, run_events
from app.services.workspace import workspace_service
from app.utils.security import sanitize_filename
from sqlalchemy import select

_HTTP = re.compile(r"HTTP[ _]?(?P<code>\d{3})", re.I)
_PATH = re.compile(r"(POST|GET|PUT|PATCH|DELETE)\s+(/[A-Za-z0-9_\-/{}.]*)")
_FIELD = re.compile(r"['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]")
_PIPELINE_AGENTS = {"planner", "coder", "tester", "reviewer", "evaluation"}


def _stopping_agent(events: list[Any], error: str) -> str | None:
    text = (error or "").strip().lower()
    for name in ("coder", "planner", "tester", "reviewer", "evaluation"):
        if text.startswith(f"{name} failed") or f"the {name} stage timed out" in text or text.startswith(f"{name} timed out"):
            return name
    for event in reversed(events):
        agent = str(getattr(event, "agent", "") or "").lower()
        if agent not in _PIPELINE_AGENTS:
            continue
        status = str(getattr(event, "status", "") or "").upper()
        label = str(getattr(event, "event", "") or "").lower()
        if status in {"FAILED", "FAIL"} or "failed" in label or "timed_out" in label:
            return agent
    return None


def _stage_guidance(agent: str, error: str) -> tuple[str, list[str]]:
    text = error.lower()
    if agent == "coder" and ("timed out" in text or "timeout" in text):
        return (
            "The coder stage exceeded its deadline while waiting for the model provider.",
            [
                "Retry or resume the coder stage to continue from the files already saved in the workspace.",
                "If the configured model repeatedly hits completion-token limits or responds slowly, switch to a faster model or cap reasoning tokens.",
            ],
        )
    if agent == "coder" and ("completion-token limit" in text or "finish_reason=length" in text) and "manifest" not in text:
        return (
            "The model hit its completion-token limit while generating a project file.",
            [
                "Retry or resume the coder stage; completed valid files are kept on disk and skipped on resume.",
                "If truncation repeats on free reasoning models, reduce reasoning token overhead or increase CODER_FILE_MAX_OUTPUT_TOKENS.",
            ],
        )
    if agent == "coder" and ("not valid json" in text or "incomplete json" in text):
        return (
            "The coder response was not valid JSON. finish_reason=stop does not make that response valid.",
            [
                "Retry the coder. The response has to be one JSON object, with any explanation left out.",
                "Leave the tests alone until that manifest has been saved.",
                "Do not install a package to fix this response.",
            ],
        )
    if agent == "coder" and any(token in text for token in ("manifest", "schema", "files list")):
        return (
            "The coder response was not a JSON object with a files list. finish_reason=stop does not make that response valid.",
            [
                "Retry the coder so it returns only the manifest object. File contents belong in a later response.",
                "Leave the tests alone until that manifest has been saved.",
                "Do not install a package to fix this response.",
            ],
        )
    if agent == "coder":
        return (
            error,
            [
                "Read the coder error and retry the coder after the response can be saved.",
                "An earlier pytest result is not the reason this run stopped.",
            ],
        )
    return (
        error,
        [
            "Read the planner error and retry planning.",
            "An earlier pytest result is not the reason this run stopped.",
        ],
    )


def _next_steps(agent: str, error: str = "") -> list[str]:
    text = (error or "").lower()
    if agent == "coder":
        if ("timed out" in text or "timeout" in text or "completion-token limit" in text) and "manifest" not in text:
            return [
                "Inspect the coder timeout or truncation diagnostic. Previously saved workspace files are preserved.",
                "Retry or resume the coder stage to generate only the remaining missing files.",
            ]
        return [
            "Read the coder error. The manifest has to be a JSON object with a files list.",
            "Retry the coder. Tester does not run again until that manifest is saved.",
        ]
    if agent == "planner":
        return [
            "Read the planner error.",
            "Retry planning without restarting from a later stage.",
        ]
    return [
        "Review the stored tester log and evaluation failures.",
        "Apply a targeted fix or edit the generated files.",
        "Retry the failed stage without restarting the entire workflow unless the plan itself is wrong.",
    ]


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
    actual_error = (run.error_message or "").strip() or str(tester.get("errors") or "") or str((latest_eval.failures if latest_eval else []) or "")
    if not actual_error:
        actual_error = "No error payload is stored for this run."
    agent = _stopping_agent(events, actual_error) or (failed_event.agent if failed_event else _agent_for_phase(stage))

    classified = _classify_stored_pytest(run.project_id, log, tester)
    context_note = ""
    if agent in {"coder", "planner"}:
        if classified and classified.get("cause"):
            context_note = "An earlier tester run failed while importing the generated application. That result did not stop this run."
        cause, suggestions = _stage_guidance(agent, actual_error)
        log = ""
    else:
        if classified and classified.get("cause"):
            specific = str(classified["cause"])
            if specific not in actual_error:
                actual_error = f"{specific}\n\nStored result: {actual_error}"
        cause, suggestions = _infer_cause(
            log + " " + actual_error,
            tester,
            reviewer,
            latest_eval,
            classified=classified,
        )
    files = list(coder.get("files_created") or coder.get("files") or [])
    if isinstance(files, list) and files and isinstance(files[0], dict):
        files = [str(f.get("path")) for f in files if f.get("path")]
    if not files and run.project_id:
        files = workspace_service.existing_files(run.project_id)

    failed = (
        run.status in {"failed", "cancelled", "timed_out", "interrupted"}
        or str(tester.get("status")).upper() in {"FAIL", "FAILED"}
        or (latest_eval and latest_eval.status == "FAIL")
        or str(reviewer.get("status")).upper() == "FAIL"
    )

    failure_class = str((classified or {}).get("failure_class") or tester.get("failure_class") or "")
    external_research = (
        serpapi_service.research_for_failure(
            f"{log}\n{actual_error}".strip(),
            failure_class=failure_class,
            run_id=run.id,
        )
        if failed and agent not in {"coder", "planner"}
        else serpapi_service.research_for_failure("", run_id=run.id)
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
        "logs": log,
        "test_status": tester.get("status"),
        "tests_failed": tester.get("tests_failed"),
        "review_status": reviewer.get("status"),
        "evaluation_status": latest_eval.status if latest_eval else None,
        "evaluation_failures": list(latest_eval.failures) if latest_eval else [],
        "affected_files": files[:40],
        "likely_cause": cause,
        "context_note": context_note,
        "recommended_solutions": suggestions,
        "next_steps": _next_steps(agent, actual_error),
        "external_research": external_research,
        "diagnosis_route": resolve_stage_route("diagnosis"),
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


def _suggestions_for(kind: str) -> list[str]:
    if kind == "import_error":
        return [
            "Open the import named in the traceback and point it at a module that exists in the generated project.",
            "Do not pip-install the missing name unless it is listed in that project's dependency manifest.",
            "Retry Tester after the import succeeds. This is not a passing test.",
        ]
    if kind == "missing_dependency":
        return [
            "Install the named package in an isolated environment for this generated project, using the same interpreter that runs pytest.",
            "Do not install generated-project dependencies into the global interpreter.",
            "Do not treat this pytest result as a passing or failing assertion.",
        ]
    if kind == "config_error":
        return ["Fix the pytest configuration or arguments named in the traceback.", "Retry Tester after pytest can start."]
    if kind == "build_failure":
        return ["Read the startup or build traceback.", "Fix the application entrypoint, then retry Tester."]
    if kind == "syntax_error":
        return ["Use the filename and line number in the syntax diagnostic.", "Retry the Coder stage after the file parses."]
    if kind == "collection_error":
        return ["Fix the collection error named in the traceback.", "Retry Tester only after collection succeeds."]
    if kind == "assertion_failure":
        return ["Open the failing assertion in the traceback.", "Update the implementation or the test, then retry Tester."]
    if kind == "runtime_exception":
        return ["Use the exception in the traceback to fix the failing code.", "Retry Tester after the exception is gone."]
    if kind == "timeout":
        return ["Inspect the last pytest output.", "Retry Tester after the timeout configuration is sufficient."]
    if kind == "infrastructure":
        return ["Fix the test-runner environment, then retry Tester.", "Do not treat this as a passing test."]
    return ["Inspect the stored traceback.", "Retry the failed stage after a real code change."]


def _classify_stored_pytest(project_id: str, log: str, tester: dict[str, Any]) -> dict[str, Any] | None:
    if not log.strip():
        return None
    workspace = workspace_service.root / sanitize_filename(project_id or "")
    returncode = tester.get("returncode")
    try:
        code = int(returncode) if returncode is not None else 1
    except (TypeError, ValueError):
        code = 1
    return classify_pytest_result(
        log,
        code,
        executed=bool(tester.get("executed")),
        timed_out=bool(tester.get("timed_out")),
        workspace=workspace if workspace.is_dir() else None,
        interpreter=str(tester.get("interpreter") or ""),
    )


def _infer_cause(
    blob: str,
    tester: dict[str, Any],
    reviewer: dict[str, Any],
    latest_eval: Any,
    classified: dict[str, Any] | None = None,
) -> tuple[str, list[str]]:
    if classified and classified.get("cause"):
        kind = str(classified.get("failure_class") or "")
        if kind in {
            "import_error",
            "missing_dependency",
            "config_error",
            "build_failure",
            "syntax_error",
            "collection_error",
            "timeout",
            "infrastructure",
        }:
            return str(classified["cause"]), _suggestions_for(kind)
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
    elif "syntaxerror" in text or "unterminated string" in text or str(tester.get("failure_class")) == "syntax_error":
        cause = "Generated Python has a syntax error, so pytest did not execute the tests."
        suggestions = [
            "Use the filename and line number in the syntax diagnostic.",
            "Regenerate the complete Python file without JSON wrapper text.",
            "Retry the Coder stage after the file parses.",
        ]
    elif "could not determine home directory" in text or str(tester.get("failure_class")) == "infrastructure":
        cause = "The test runner environment failed before the generated tests could run. This is not an assertion failure."
        suggestions = [
            "Give the sandbox a home directory and keep the platform package off the generated project's Python path.",
            "Retry Tester after the environment error is fixed. Do not treat this as a passing test.",
        ]
    elif str(tester.get("failure_class")) == "missing_dependency" or "modulenotfounderror" in text or "no module named" in text:
        cause = "A required dependency is missing. This is an environment problem, not an assertion failure."
        suggestions = [
            "Install the missing package in the sandbox interpreter, or remove the import.",
            "Do not treat this pytest result as a passing or failing assertion.",
        ]
    elif str(tester.get("failure_class")) == "timeout" or "pytest timed out" in text:
        cause = "The test runner timed out before producing a result."
        suggestions = ["Inspect the last pytest output.", "Retry Tester after the timeout configuration is sufficient."]
    elif str(tester.get("failure_class")) == "collection_error" or "error collecting" in text:
        cause = "Pytest failed during collection, before any test ran."
        suggestions = ["Fix the import or syntax error named in the log.", "Retry Tester only after collection succeeds."]
    elif "assertionerror" in text or str(tester.get("failure_class")) == "assertion_failure" or str(tester.get("status")).upper() in {"FAIL", "FAILED"}:
        if classified and classified.get("cause") and str(classified.get("failure_class")) in {"assertion_failure", "runtime_exception"}:
            cause = str(classified["cause"])
            suggestions = _suggestions_for(str(classified["failure_class"]))
        else:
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
        suggestions = ["Set the configured provider API key on the server. Do not put the key in frontend code."]

    if not suggestions:
        suggestions = ["Inspect logs for this run.", "Retry the failed stage after a real code change."]
    return cause, suggestions
