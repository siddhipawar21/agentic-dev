from __future__ import annotations

import ast
import hashlib
import json
import logging
import re
import time
from typing import Any

from app.agents.base import BaseAgent
from app.agents.coder_coordinator import (
    CoderCoordinator,
    build_raw_manifest_from_plan,
)
from app.services.execution import stop_reason
from app.agents.llm import (
    CODER_FILE_CONTINUE_SYSTEM,
    CODER_FILE_RETRY_SYSTEM,
    CODER_FILE_SYSTEM,
    CODER_MANIFEST_CONTINUE_SYSTEM,
    CODER_MANIFEST_RETRY_SYSTEM,
    CODER_MANIFEST_SYSTEM,
    CODER_REPAIR_SYSTEM,
    IncompleteJSONError,
    LLMCallError,
    classify_llm_exception,
    get_llm,
    parse_complete_json_object,
    resolve_agent_llm,
    retry_delay_seconds,
)
from app.services.serpapi_service import serpapi_service
from app.utils.security import is_allowed_generated_file, redact_sensitive
from app.config import get_settings
from app.logging_config import log_event
from app.runtime.detect import detect_app_type
from app.services.git_svc import git_service
from app.services.workspace import workspace_service
from app.services.file_validation import (
    parse_python_ast_diagnostic,
    repair_python_syntax_deterministically,
    validate_file_content,
)
from app.utils.paths import PathTraversalError, safe_workspace_path

_MARKDOWN_FILE = re.compile(r"```(?:python|py)\s*([^\n`]*)\n(.*?)```", re.DOTALL | re.IGNORECASE)
_PATH_COMMENT = re.compile(r"^\s*#\s*(?:file|path):\s*(\S+\.py)\s*$", re.IGNORECASE)
_JSON_CLOSER_LINE = re.compile(r"""^\s*\\?["']\s*[\}\]]+[\s,]*$""")
_TRAILING_JSON_CLOSER = re.compile(r"""\s*\\?["']\s*[\}\]]+[\s,]*$""")


def _normalize_files(raw: Any) -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path") or item.get("filename") or "").strip().replace("\\", "/")
            content = item.get("content")
            if path and content is not None and ".." not in path.split("/"):
                files.append({"path": path.lstrip("/"), "content": str(content)})
    elif isinstance(raw, dict):
        for path, content in raw.items():
            rel = str(path).strip().replace("\\", "/")
            if rel and content is not None and ".." not in rel.split("/"):
                files.append({"path": rel.lstrip("/"), "content": str(content)})
    return files


def _excerpt(content: str, lineno: int | None) -> str:
    lines = content.splitlines()
    if not lines:
        return ""
    if not lineno:
        selected = range(min(len(lines), 12))
    else:
        selected = range(max(0, lineno - 6), min(len(lines), lineno + 5))
    return "\n".join(f"{index + 1}: {lines[index]}" for index in selected)


def file_syntax_diagnostics(files: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Parse generated files (Python, JSON, YAML, HTML, CSS, JS/TS, TOML, requirements) without executing them."""
    issues: list[dict[str, Any]] = []
    for item in files:
        path = str(item.get("path") or "")
        content = str(item.get("content") if item.get("content") is not None else "")
        if not path:
            continue
        is_valid, status, errs = validate_file_content(path, content)
        if not is_valid:
            first_err = errs[0] if errs else f"{path}: syntax error"
            line = 1
            if "line " in first_err:
                try:
                    line = int(first_err.split("line ")[1].split(":")[0].split(" ")[0].rstrip(","))
                except Exception:
                    line = 1
            issues.append(
                {
                    "path": path,
                    "line": line,
                    "message": first_err,
                    "excerpt": _excerpt(content, line) if content else "",
                    "text": first_err,
                }
            )
    return issues


def python_syntax_diagnostics(files: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Parse generated files across supported languages without executing them."""
    return file_syntax_diagnostics(files)


def _validate_python_files(files: list[dict[str, str]]) -> list[str]:
    """Return syntax errors for generated Python files without executing them."""
    return [item["text"] for item in python_syntax_diagnostics(files)]


def recover_leaked_json_tail(content: str) -> str | None:
    """Drop a trailing JSON closer when that is what makes the file unparsable.

    The closer is removed only when the result is valid Python. Quotes and
    brackets that belong to the program are left in place.
    """
    try:
        ast.parse(content)
        return None
    except SyntaxError as exc:
        lineno = exc.lineno
    if not lineno:
        return None
    lines = content.splitlines()
    index = lineno - 1
    if index < 0 or index >= len(lines):
        return None
    candidates: list[str] = []
    if _JSON_CLOSER_LINE.match(lines[index]):
        kept = lines[:index] + lines[index + 1 :]
        candidates.append("\n".join(kept) + ("\n" if kept else ""))
    stripped = _TRAILING_JSON_CLOSER.sub("", lines[index])
    if stripped != lines[index]:
        replaced = lines[:]
        replaced[index] = stripped.rstrip()
        candidates.append("\n".join(replaced) + "\n")
    for candidate in candidates:
        if not candidate.strip():
            continue
        try:
            ast.parse(candidate)
        except SyntaxError:
            continue
        return candidate
    return None


def _recover_python_files(files: list[dict[str, str]]) -> tuple[list[dict[str, str]], list[str]]:
    prepared: list[dict[str, str]] = []
    notes: list[str] = []
    for item in files:
        path = str(item.get("path") or "")
        content = str(item.get("content") if item.get("content") is not None else "")
        if path.endswith(".py"):
            recovered = recover_leaked_json_tail(content)
            if recovered is not None:
                notes.append(f"{path}: removed a trailing JSON wrapper that is not valid Python")
                content = recovered
        prepared.append({"path": path, "content": content})
    return prepared, notes


def _markdown_python_files(text: str, expected_path: str = "") -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    for match in _MARKDOWN_FILE.finditer(text or ""):
        header = match.group(1).strip().strip("`")
        body = match.group(2)
        header = re.sub(r"^(?:file|path)\s*:\s*", "", header, flags=re.IGNORECASE).strip()
        path = header if header.endswith(".py") and " " not in header else ""
        body_lines = body.splitlines()
        if not path and body_lines:
            comment = _PATH_COMMENT.match(body_lines[0])
            if comment:
                path = comment.group(1)
        if not path and expected_path:
            path = expected_path
        path = path.replace("\\", "/").lstrip("/")
        if not path or ".." in path.split("/"):
            continue
        if body and not body.endswith("\n"):
            body += "\n"
        files.append({"path": path, "content": body})
    return files


def _files_from_response(raw: str, expected_path: str = "") -> tuple[list[dict[str, str]], list[str], bool]:
    try:
        parsed = parse_complete_json_object(raw)
    except ValueError:
        recovered = _markdown_python_files(raw, expected_path=expected_path)
        if recovered:
            return recovered, ["Recovered files from markdown fences after JSON parsing failed."], False
        return [], ["Coder did not return valid JSON file payloads. No demo fallback is used in Real Mode."], True
    notes = parsed.get("notes") or []
    if isinstance(notes, str):
        notes = [notes]
    raw_files = parsed.get("files")
    if not raw_files and isinstance(parsed, dict) and ("content" in parsed):
        inferred_path = parsed.get("path") or parsed.get("filename") or expected_path
        if inferred_path:
            raw_files = [{"path": inferred_path, "content": parsed.get("content")}]
    normalized = _normalize_files(raw_files)
    if not normalized and expected_path and isinstance(raw_files, list) and len(raw_files) == 1 and isinstance(raw_files[0], dict) and "content" in raw_files[0]:
        normalized = _normalize_files([{"path": expected_path, "content": raw_files[0]["content"]}])
    return normalized, [str(item) for item in notes], False


def _merge_files(base: list[dict[str, str]], updates: list[dict[str, str]]) -> list[dict[str, str]]:
    merged = {item["path"]: item for item in base if item.get("path")}
    for item in updates:
        if item.get("path"):
            merged[item["path"]] = item
    return list(merged.values())


def _preserve_valid_python(base: list[dict[str, str]], updates: list[dict[str, str]]) -> list[dict[str, str]]:
    """Keep a syntactically valid file when a later response is incomplete or invalid."""
    current = {item["path"]: item["content"] for item in base if item.get("path")}
    merged = _merge_files(base, updates)
    kept: list[dict[str, str]] = []
    for item in merged:
        path = item["path"]
        previous = current.get(path)
        if previous is None:
            kept.append(item)
            continue
        previous_ok, _, _ = validate_file_content(path, previous)
        updated_content = str(item.get("content") if item.get("content") is not None else "")
        updated_ok, _, _ = validate_file_content(path, updated_content)
        if previous_ok and not updated_ok:
            kept.append({"path": path, "content": previous})
            continue
        kept.append(item)
    return kept


def _repair_limit(context: dict[str, Any]) -> int:
    raw = context.get("max_syntax_repairs")
    if raw is None:
        raw = get_settings().max_syntax_repairs
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = 2
    return max(0, min(value, 5))


def _repair_prompt(diagnostics: list[dict[str, Any]], files: list[dict[str, str]]) -> str:
    broken = {item["path"] for item in diagnostics}
    payload = {
        "syntax_errors": [
            {
                "path": item["path"],
                "line": item["line"],
                "message": item["message"],
                "excerpt": item["excerpt"],
            }
            for item in diagnostics
        ],
        "files": [
            {"path": item["path"], "content": item["content"][:12000]}
            for item in files
            if item["path"] in broken
        ],
        "instruction": "Return one corrected complete file in {\"files\":[{\"path\":\"...\",\"content\":\"...\"}]}. Repair only the affected syntax/import section and preserve all valid existing code.",
    }
    return json.dumps(payload)[:16000]


_STOP_KINDS = {"authentication", "quota", "credits"}


class ResponseSchemaError(ValueError):
    """A complete JSON object that does not match the expected schema."""


def _can_continue_json(excerpt: str) -> bool:
    body = excerpt.lstrip()
    return body.startswith("{") or body.startswith("```")


def _note_coder_progress(context: dict[str, Any], operation: str) -> None:
    run_id = str(context.get("run_id") or "")
    if not run_id:
        return
    from app.graph.nodes import persist_run

    persist_run(run_id, current_operation=operation, latest_diagnostic=operation)


def _existing_workspace_file(project_id: str, relative: str) -> str:
    try:
        text = workspace_service.read_file(project_id, relative)
    except (FileNotFoundError, ValueError, OSError):
        return ""
    return text if text.strip() else ""


def _python_parses(content: str) -> bool:
    try:
        ast.parse(content)
    except SyntaxError:
        return False
    return True


def _checkpoint_generated_file(context: dict[str, Any], project_id: str, relative: str, content: str) -> None:
    valid_ok, _, errs = validate_file_content(relative, content)
    if not valid_ok:
        _note_coder_progress(context, f"Validation rejected {relative}: {errs[0] if errs else 'syntax error'}")
        return

    clean_path = relative.replace("\\", "/")
    if clean_path.endswith("package.json"):
        existing_text = _existing_workspace_file(project_id, clean_path)
        if existing_text and existing_text.strip():
            existing_ok, _, _ = validate_file_content(clean_path, existing_text)
            if existing_ok:
                try:
                    old_pkg = json.loads(existing_text)
                    new_pkg = json.loads(content)
                    if isinstance(old_pkg, dict) and isinstance(new_pkg, dict):
                        for section in ("scripts", "dependencies", "devDependencies"):
                            if section in old_pkg and isinstance(old_pkg[section], dict):
                                if section not in new_pkg or not isinstance(new_pkg[section], dict):
                                    new_pkg[section] = {}
                                for k, v in old_pkg[section].items():
                                    if k not in new_pkg[section]:
                                        new_pkg[section][k] = v
                        content = json.dumps(new_pkg, indent=2)
                except Exception:
                    pass

    try:
        workspace_service.write_file(project_id, relative, content)
    except (ValueError, OSError) as exc:
        _note_coder_progress(context, f"Could not save {relative}: {exc}")
        return
    _note_coder_progress(context, f"Saved {relative}")


def _make_single_file_repair(
    context: dict[str, Any],
    repair_llm: Any,
    file_budget: int,
) -> Any:
    def _repair(task: Any, broken_content: str, issues: list[str], guard: Any) -> tuple[str | None, list[dict[str, Any]]]:
        if not issues:
            return broken_content, []
        path = getattr(task, "path", "")
        working_content = broken_content
        has_unmatched_closer = any("unmatched" in iss.lower() for iss in issues)
        if path.endswith(".py") and (has_unmatched_closer or context.get("enforce_file_contracts")):
            det_repaired, det_fixed, _ = repair_python_syntax_deterministically(path, working_content)
            if det_fixed:
                working_content = det_repaired
                if all("syntax error" in iss.lower() for iss in issues):
                    return working_content, [{"stage": "deterministic_syntax_repair", "path": path}]

        ast_diag = parse_python_ast_diagnostic(path, working_content) if path.endswith(".py") else None
        repair_payload = json.dumps({
            "path": path,
            "errors": issues[:5],
            "ast_diagnostic": (
                {
                    "line": ast_diag.get("line"),
                    "offset": ast_diag.get("offset"),
                    "offending_line": ast_diag.get("offending_line"),
                    "excerpt": ast_diag.get("excerpt"),
                }
                if ast_diag and not ast_diag.get("ok")
                else None
            ),
            "content": working_content[:12000],
            "instruction": (
                f"Fix all reported syntax/import/json issues in {path}. "
                f"Preserve all valid existing code, never import {path} from itself, and return the complete file in "
                f"{{\"files\":[{{\"path\":\"{path}\",\"content\":\"...\"}}]}}"
            ),
        })[:16000]
        calls: list[dict[str, Any]] = []
        try:
            raw, usage = _complete_coder_llm(
                repair_llm,
                CODER_REPAIR_SYSTEM,
                repair_payload,
                file_budget,
                _coder_reasoning_body(str(getattr(repair_llm, "name", "")), attempt=1, last_kind="invalid_syntax"),
            )
            calls.append({"stage": "single_file_repair", "path": path, "usage": usage})
            repaired_files, _, rep_failed = _files_from_response(raw, expected_path=path)
            if not rep_failed and repaired_files:
                for item in repaired_files:
                    if item.get("path") == path and item.get("content"):
                        candidate = str(item["content"])
                        if path.endswith(".py") and (candidate.strip() != broken_content.strip() or has_unmatched_closer):
                            det_c, det_ok, _ = repair_python_syntax_deterministically(path, candidate)
                            if det_ok:
                                candidate = det_c
                        return candidate, calls
                if len(repaired_files) == 1 and repaired_files[0].get("content"):
                    candidate = str(repaired_files[0]["content"])
                    if path.endswith(".py") and (candidate.strip() != broken_content.strip() or has_unmatched_closer):
                        det_c, det_ok, _ = repair_python_syntax_deterministically(path, candidate)
                        if det_ok:
                            candidate = det_c
                    return candidate, calls
        except Exception:
            pass
        if working_content != broken_content:
            return working_content, calls
        return None, calls

    return _repair


def _should_stop(context: dict[str, Any] | None) -> bool:
    stopper = (context or {}).get("should_stop")
    if not callable(stopper):
        return False
    try:
        return bool(stopper())
    except Exception:
        return False
logger = logging.getLogger(__name__)


def _coder_diagnostic(
    context: dict[str, Any],
    *,
    stage: str,
    target: str,
    provider: str,
    budget: int,
    attempt: int,
    usage: dict[str, Any] | None,
    exc: BaseException | None,
    generation_mode: str,
    generation_status: str,
) -> dict[str, Any]:
    """Fields for one coder model call. Secrets are not included."""
    usage = usage or {}
    cause = exc.__cause__ if exc is not None else None
    diagnostic = {
        "run_id": context.get("run_id") or "",
        "project_id": context.get("project_id") or "",
        "generation_mode": generation_mode,
        "stage": stage,
        "target": target,
        "provider": provider,
        "model": str(usage.get("model") or get_settings().model_name),
        "output_budget": int(usage.get("output_budget") or budget),
        "finish_reason": str(usage.get("finish_reason") or ""),
        "retry": attempt,
        "exception_type": type(cause).__name__ if cause is not None else (type(exc).__name__ if exc else ""),
        "generation_status": generation_status,
    }
    log_event(
        logger,
        "coder.llm_call",
        run_id=diagnostic["run_id"] or None,
        project_id=diagnostic["project_id"] or None,
        agent="coder",
        status=generation_status,
        generation_mode=generation_mode,
        stage=stage,
        target=target,
        provider=provider,
        model=diagnostic["model"],
        output_budget=diagnostic["output_budget"],
        finish_reason=diagnostic["finish_reason"],
        retry=attempt,
        exception_type=diagnostic["exception_type"],
        generation_status=generation_status,
    )
    return diagnostic


def _bounded_int(context: dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    raw = context.get(key)
    if raw is None:
        raw = getattr(get_settings(), key)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = default
    return max(low, min(value, high))


def _path_rank(path: str) -> int:
    name = path.rsplit("/", 1)[-1].lower()
    if name == "readme.md" or path.startswith("docs/"):
        return 2
    if (
        name.startswith("test_")
        or name.endswith("_test.py")
        or path.startswith("tests/")
        or "/tests/" in f"/{path}"
    ):
        return 1
    return 0


def order_paths(paths: list[str], dependencies: dict[str, list[str]] | None = None) -> list[str]:
    """Place modules before the files that import them, then tests, then docs."""
    dependencies = dependencies or {}
    unique: list[str] = []
    for path in paths:
        if path not in unique:
            unique.append(path)
    deps: dict[str, list[str]] = {}
    for path in unique:
        declared = [item for item in dependencies.get(path) or [] if item in unique and item != path]
        if declared:
            deps[path] = list(dict.fromkeys(declared))
        else:
            deps[path] = [other for other in unique if _path_rank(other) < _path_rank(path)]
    incoming = {path: 0 for path in unique}
    children: dict[str, list[str]] = {path: [] for path in unique}
    for path, parents in deps.items():
        for parent in parents:
            children[parent].append(path)
            incoming[path] += 1
    ready = [path for path in unique if incoming[path] == 0]
    ordered: list[str] = []
    while ready:
        ready.sort(key=lambda item: (_path_rank(item), unique.index(item)))
        current = ready.pop(0)
        ordered.append(current)
        for child in children[current]:
            incoming[child] -= 1
            if incoming[child] == 0:
                ready.append(child)
    if len(ordered) != len(unique):
        raise ValueError("Manifest file dependencies contain a cycle")
    return ordered


def _normalize_manifest_path(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw or raw.startswith(("/", "\\")) or (len(raw) > 2 and raw[1] == ":"):
        return None
    rel = raw.replace("\\", "/").lstrip("/")
    if ".." in rel.split("/"):
        return None
    return rel


def _plan_brief(plan: dict[str, Any]) -> dict[str, Any]:
    objective = plan.get("project_objective") or plan.get("project_goal") or ""
    requirements = plan.get("requirements_summary") or plan.get("requirements") or []
    if isinstance(requirements, str):
        requirements = [requirements]
    steps = plan.get("implementation_steps") or []
    if not steps and isinstance(plan.get("tasks"), list):
        steps = [
            item.get("description") or item.get("title") or str(item)
            if isinstance(item, dict)
            else str(item)
            for item in plan["tasks"][:6]
        ]
    planned: list[str] = []
    for item in plan.get("files") or []:
        if isinstance(item, str) and item.strip():
            planned.append(item.strip())
        elif isinstance(item, dict) and str(item.get("path") or "").strip():
            planned.append(str(item["path"]).strip())
    return {
        "objective": str(objective)[:400],
        "requirements": [str(item)[:200] for item in list(requirements)[:6]],
        "steps": [str(item)[:200] for item in list(steps)[:6]],
        "planned_files": planned[:14],
    }


def _interface_lines(path: str, content: str) -> list[str]:
    if not path.endswith(".py"):
        text = content.strip()
        return [text[:400]] if text else []
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []
    lines: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            lines.append(f"class {node.name}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [arg.arg for arg in node.args.args]
            lines.append(f"def {node.name}({', '.join(args)})")
    return lines[:20]


def _coder_reasoning_body(provider: str, *, attempt: int = 1, last_kind: str = "") -> dict[str, Any] | None:
    """One OpenRouter reasoning control so reasoning tokens do not starve JSON output."""
    if provider != "openrouter":
        return None
    if attempt > 1 and last_kind in {"truncated", "empty", "invalid_json"}:
        return {"reasoning_mode": "max_tokens", "reasoning": {"max_tokens": 256}}
    return {"reasoning_mode": "effort", "reasoning": {"effort": "minimal"}}


def _complete_coder_llm(
    llm: Any,
    system: str,
    user: str,
    budget: int,
    extra: dict[str, Any] | None,
) -> tuple[str, dict[str, Any]]:
    import inspect

    kwargs: dict[str, Any] = {"max_output_tokens": budget}
    try:
        parameters = inspect.signature(llm.complete).parameters
        accepts_extra = "request_extra_body" in parameters or any(
            item.kind is inspect.Parameter.VAR_KEYWORD for item in parameters.values()
        )
    except (TypeError, ValueError):
        accepts_extra = False
    if extra is not None and accepts_extra:
        kwargs["request_extra_body"] = extra
    return llm.complete(system, user, **kwargs)


def _one_json_call(
    llm: Any,
    system: str,
    user: str,
    budget: int,
    *,
    stage: str,
    target: str,
    request_extra_body: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    started = time.monotonic()
    try:
        raw, usage = _complete_coder_llm(llm, system, user, budget, request_extra_body)
    except LLMCallError as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        raise LLMCallError(
            exc.kind,
            f"{stage} for {target} failed: {exc}",
            usage={**exc.usage, "target": target, "stage": stage, "max_output_tokens": budget, "latency_ms": elapsed_ms},
            retryable=exc.retryable,
        ) from exc
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        classified = classify_llm_exception(exc)
        if classified is None:
            raise
        raise LLMCallError(
            classified.kind,
            f"{stage} for {target} failed: {classified}",
            usage={**classified.usage, "target": target, "stage": stage, "max_output_tokens": budget, "latency_ms": elapsed_ms},
            retryable=classified.retryable,
        ) from exc
    elapsed_ms = int((time.monotonic() - started) * 1000)
    usage = {
        **usage,
        "target": target,
        "stage": stage,
        "max_output_tokens": budget,
        "latency_ms": elapsed_ms,
        "response_fingerprint": hashlib.sha256(str(raw or "").encode("utf-8", errors="replace")).hexdigest(),
    }
    if not str(raw or "").strip():
        raise LLMCallError(
            "empty",
            f"{stage} for {target} returned an empty response.",
            usage=usage,
            retryable=True,
        )
    try:
        return parse_complete_json_object(raw), usage
    except IncompleteJSONError as exc:
        usage = {**usage, "response_excerpt": redact_sensitive(str(raw or ""))[:2000]}
        raise LLMCallError(
            "truncated",
            f"{stage} for {target} returned incomplete JSON. finish_reason={usage.get('finish_reason') or 'unknown'} does not prove the object is complete.",
            usage=usage,
            retryable=True,
        ) from exc
    except ValueError as exc:
        usage = {**usage, "response_excerpt": redact_sensitive(str(raw or ""))[:500]}
        raise LLMCallError(
            "invalid_json",
            f"{stage} for {target} was not valid JSON.",
            usage=usage,
            retryable=True,
        ) from exc


def _content_from_file_payload(payload: dict[str, Any], expected_path: str) -> str:
    if "content" in payload and "files" not in payload:
        path = payload.get("path")
        content = payload.get("content")
        complete = payload.get("complete", True)
    elif isinstance(payload.get("files"), list) and len(payload["files"]) == 1 and isinstance(payload["files"][0], dict):
        item = payload["files"][0]
        path = item.get("path")
        content = item.get("content")
        complete = item.get("complete", payload.get("complete", True))
    else:
        raise ResponseSchemaError(f"{expected_path}: expected one complete file")
    normalized = _normalize_manifest_path(path)
    if normalized != expected_path:
        raise ResponseSchemaError(f"{expected_path}: response path does not match the requested file")
    if complete is False:
        raise ResponseSchemaError(f"{expected_path}: the model marked the file incomplete")
    if content is None:
        raise ResponseSchemaError(f"{expected_path}: file content is missing")
    text = str(content)
    if not text.strip() and not expected_path.endswith("__init__.py"):
        raise ResponseSchemaError(f"{expected_path}: file content is empty")
    return text


def _manifest_specs(payload: dict[str, Any], project_id: str, max_files: int) -> tuple[list[dict[str, Any]], list[str]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("files"), list):
        raise ResponseSchemaError("Manifest must be a JSON object with a files list")
    items = payload["files"]
    if any(isinstance(item, dict) and str(item.get("content") or "").strip() for item in items):
        raise ResponseSchemaError("Manifest must not contain file contents")
    if len(items) > max_files:
        raise ResponseSchemaError(f"Manifest lists {len(items)} files; the limit is {max_files}")
    if not items:
        raise ResponseSchemaError("Manifest has no files")
    root = workspace_service.project_dir(project_id)
    specs: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            errors.append("Manifest entry is not an object")
            continue
        raw_path = str(item.get("path") or "").strip()
        path = _normalize_manifest_path(raw_path)
        required = item.get("required", True) is not False
        if not path:
            errors.append(f"{raw_path or '(blank)'}: unsafe or empty path")
            continue
        try:
            candidate = safe_workspace_path(root, path)
        except PathTraversalError:
            errors.append(f"{path}: unsafe path")
            continue
        if not is_allowed_generated_file(candidate):
            errors.append(f"{path}: file type is not allowed")
            continue
        if path in seen:
            errors.append(f"{path}: duplicate path")
            continue
        purpose = str(item.get("purpose") or "").strip()
        if not purpose:
            errors.append(f"{path}: purpose is required")
            continue
        depends = []
        for dep in item.get("depends_on") or []:
            normalized = _normalize_manifest_path(dep)
            if normalized and normalized != path:
                depends.append(normalized)
        seen.add(path)
        specs.append(
            {
                "path": path,
                "purpose": purpose[:160],
                "depends_on": depends,
                "syntax_validation": bool(item.get("syntax_validation", path.endswith(".py"))) or path.endswith(".py"),
                "required": required,
            }
        )
    if not specs:
        raise ResponseSchemaError("Manifest has no safe files. " + "; ".join(errors))
    ordered = order_paths([item["path"] for item in specs], {item["path"]: item["depends_on"] for item in specs})
    by_path = {item["path"]: item for item in specs}
    return [by_path[path] for path in ordered], errors


def _call_with_retries(
    llm: Any,
    *,
    attempts: int,
    budget: int,
    stage: str,
    target: str,
    prompt_for,
    accept=None,
    context: dict[str, Any] | None = None,
    retry_context: dict[str, str] | None = None,
) -> tuple[Any, list[dict[str, Any]], LLMCallError | None]:
    seen: set[str] = set()
    calls: list[dict[str, Any]] = []
    last: LLMCallError | None = None
    provider = str(getattr(llm, "name", "") or "")
    call_context = context or {}
    holder = retry_context if retry_context is not None else {}

    def remember(attempt: int, usage: dict[str, Any], exc: BaseException | None, status: str) -> dict[str, Any]:
        recorded = {
            **usage,
            "diagnostic": _coder_diagnostic(
                call_context,
                stage=stage,
                target=target,
                provider=provider,
                budget=budget,
                attempt=attempt,
                usage=usage,
                exc=exc,
                generation_mode="incremental",
                generation_status=status,
            ),
        }
        calls.append(recorded)
        return recorded

    max_attempts = attempts
    bonus_granted = False
    attempt = 0
    while attempt < max_attempts:
        attempt += 1
        if attempt > 1 and _should_stop(call_context):
            break
        system, user = prompt_for(attempt)
        extra_body = _coder_reasoning_body(
            provider,
            attempt=attempt,
            last_kind=str(holder.get("kind") or ""),
        )
        try:
            payload, usage = _one_json_call(
                llm,
                system,
                user,
                budget,
                stage=stage,
                target=target,
                request_extra_body=extra_body,
            )
        except LLMCallError as exc:
            last = exc
            remember(attempt, exc.usage, exc, "failed")
            excerpt = str(exc.usage.get("response_excerpt") or "")
            if exc.kind == "truncated" and _can_continue_json(excerpt):
                holder["kind"] = "truncated"
                holder["excerpt"] = excerpt[:2000]
            elif exc.kind == "truncated":
                holder["kind"] = "truncated"
                holder["excerpt"] = ""
            elif exc.kind == "invalid_json":
                holder["kind"] = "invalid_json"
                holder["excerpt"] = excerpt[:500]
            else:
                holder["kind"] = exc.kind
                holder["excerpt"] = ""
            if (
                not bonus_granted
                and provider == "openrouter"
                and attempts >= 2
                and (
                    "user safety" in excerpt.lower()
                    or (
                        exc.kind == "truncated"
                        and int(exc.usage.get("response_length") or 0) == 0
                        and int(exc.usage.get("reasoning_tokens") or 0) > 0
                    )
                )
            ):
                max_attempts += 1
                bonus_granted = True
            fingerprint = str(exc.usage.get("response_fingerprint") or "")
            if fingerprint and fingerprint in seen:
                previous = str(exc)
                last = LLMCallError(
                    "invalid_json",
                    f"{stage} for {target} repeated an unusable response. {previous}",
                    usage=exc.usage,
                    retryable=False,
                )
                return None, calls, last
            if fingerprint:
                seen.add(fingerprint)
            if exc.kind in {"rate_limit", "connection", "provider"} and exc.retryable and attempt < max_attempts:
                delay = retry_delay_seconds(exc, attempt)
                if delay:
                    time.sleep(delay)
                continue
            if exc.kind in _STOP_KINDS or not exc.retryable or attempt >= max_attempts:
                return None, calls, exc
            continue
        fingerprint = str(usage.get("response_fingerprint") or "")
        if fingerprint and fingerprint in seen:
            previous = str(last or "response")
            last = LLMCallError(
                "invalid_json",
                f"{stage} for {target} repeated an unusable response. {previous}",
                usage=usage,
                retryable=False,
            )
            remember(attempt, usage, last, "failed")
            return None, calls, last
        if fingerprint:
            seen.add(fingerprint)
        if accept is not None:
            try:
                accepted = accept(payload)
            except ResponseSchemaError as exc:
                last = LLMCallError(
                    "invalid_schema",
                    f"{stage} for {target} failed schema validation: {exc}",
                    usage=usage,
                    retryable=True,
                )
                remember(attempt, usage, last, "failed")
                holder["kind"] = "invalid_schema"
                holder["excerpt"] = ""
                if attempt >= max_attempts:
                    return None, calls, last
                continue
            except ValueError as exc:
                last = LLMCallError(
                    "invalid_json",
                    f"{stage} for {target} failed: {exc}",
                    usage=usage,
                    retryable=True,
                )
                remember(attempt, usage, last, "failed")
                if attempt >= max_attempts:
                    return None, calls, last
                continue
            holder["kind"] = ""
            holder["excerpt"] = ""
            remember(attempt, usage, None, "ok")
            return accepted, calls, None
        holder["kind"] = ""
        holder["excerpt"] = ""
        remember(attempt, usage, None, "ok")
        return payload, calls, None
    return None, calls, last


def _prompt_feedback(feedback: Any) -> Any:
    if not feedback:
        return ""
    if not isinstance(feedback, dict):
        return str(feedback)[:1500]
    fc = feedback.get("failure_context") if isinstance(feedback.get("failure_context"), dict) else {}
    trace = str(fc.get("traceback") or fc.get("test_output") or "")
    affected = list(feedback.get("affected_files") or fc.get("affected_files") or [])
    errors = list(fc.get("errors") or feedback.get("details") or [])
    f_class = str(feedback.get("failure_class") or fc.get("failure_class") or "")
    compact: dict[str, Any] = {
        "summary": str(feedback.get("summary") or "")[:400],
        "failure_class": f_class,
        "category": feedback.get("category") or fc.get("category") or "",
        "affected_files": affected[:10],
        "failing_command": fc.get("failing_command") or "",
        "exit_code": fc.get("exit_code"),
        "errors": [str(item)[:300] for item in errors[:5]],
    }
    if trace:
        compact["traceback"] = trace[-1200:]
    err_blob = f"{trace}\n" + "\n".join(str(item) for item in errors[:3])
    if err_blob.strip():
        web_ref = serpapi_service.research_for_failure(
            err_blob,
            failure_class=f_class,
            file_path=str(affected[0]) if affected else "",
            run_id=str(feedback.get("run_id") or ""),
        )
        if web_ref.get("ok") and web_ref.get("formatted_context"):
            compact["untrusted_web_reference"] = web_ref["formatted_context"]
    return compact


def _generate_real_files(
    llm: Any,
    context: dict[str, Any],
    request: str,
    plan: dict[str, Any],
    feedback: Any,
    repair_llm: Any = None,
) -> dict[str, Any]:
    project_id = context["project_id"]
    manifest_budget = _bounded_int(context, "coder_manifest_max_output_tokens", 2048, 256, 4096)
    file_budget = _bounded_int(context, "coder_file_max_output_tokens", 4096, 256, 8192)
    file_retries = _bounded_int(context, "coder_file_max_retries", 1, 0, 3)
    project_attempts = _bounded_int(context, "coder_max_project_attempts", 1, 1, 3)
    max_files = _bounded_int(context, "max_generated_files", 80, 8, 400)
    attempts = 1 + file_retries
    brief = _plan_brief(plan if isinstance(plan, dict) else {})
    notes: list[str] = []
    errors: list[str] = []
    calls: list[dict[str, Any]] = []
    completed: dict[str, str] = {}
    all_generated: dict[str, str] = {}
    specs: list[dict[str, Any]] = []
    rejected_required: list[str] = []
    fatal: LLMCallError | None = None
    parse_error = False
    retry_context: dict[str, str] = {"kind": "", "excerpt": ""}

    def manifest_prompt(attempt: int) -> tuple[str, str]:
        excerpt = str(retry_context.get("excerpt") or "")
        continue_manifest = attempt > 1 and retry_context.get("kind") == "truncated" and _can_continue_json(excerpt)
        if continue_manifest:
            system = CODER_MANIFEST_CONTINUE_SYSTEM
            body = {
                "incomplete_manifest": excerpt[:1800],
                "instruction": "Finish this manifest as one complete JSON object. Do not add source code.",
            }
        elif attempt > 1:
            system = CODER_MANIFEST_RETRY_SYSTEM
            body = {
                "user_request": request[:1000],
                "planned_files": brief["planned_files"],
                "instruction": "Return a shorter manifest with no source code.",
            }
            if excerpt:
                body["rejected_response"] = excerpt[:400]
                body["instruction"] = "The previous response was not one JSON object. Return only the manifest object."
        else:
            system = CODER_MANIFEST_SYSTEM
            body = {
                "user_request": request[:2000],
                **brief,
                "max_files": min(max_files, 14),
                "feedback": _prompt_feedback(feedback),
            }
            if feedback:
                body["existing_files"] = workspace_service.existing_files(project_id)[:20]
        return system, json.dumps(body)

    stopped = False
    resuming_stage = (
        context.get("skip_to") == "coder"
        or context.get("reexecution_target") == "coder"
        or bool(context.get("resume_from_checkpoint"))
    ) and not feedback
    max_workers = _bounded_int(context, "coder_max_workers", 3, 1, 8)
    stage_budget_seconds = float(
        context.get("coder_batch_timeout_seconds")
        or context.get("stage_deadline_seconds")
        or get_settings().coder_batch_timeout_seconds
    )
    task_timeout_seconds = float(
        context.get("coder_task_timeout_seconds")
        or context.get("task_timeout_seconds")
        or get_settings().coder_task_timeout_seconds
    )
    checkpoint_reserve_seconds = float(
        context["coder_checkpoint_reserve_seconds"]
        if context.get("coder_checkpoint_reserve_seconds") is not None
        else get_settings().coder_checkpoint_reserve_seconds
    )
    coordinator = CoderCoordinator(
        project_id=project_id,
        context=context,
        max_workers=max_workers,
        stage_budget_seconds=stage_budget_seconds,
        task_timeout_seconds=task_timeout_seconds,
        checkpoint_reserve_seconds=checkpoint_reserve_seconds,
    )
    worker_summary: dict[str, Any] = {}

    use_deterministic_plan_manifest = bool(context.get("prefer_plan_manifest")) or (
        str(getattr(llm, "name", "") or "") == "openrouter"
        and bool(context.get("plan_approved"))
        and not feedback
        and len(brief["planned_files"]) >= 2
        and context.get("prefer_plan_manifest", True) is not False
    )

    for _project_attempt in range(1, project_attempts + 1):
        if fatal is not None or stopped:
            break
        if _should_stop(context):
            stopped = True
            errors.append("Generation stopped because the workflow was cancelled or timed out.")
            break
        if not specs:
            payload = None
            manifest_error = None
            if use_deterministic_plan_manifest and brief["planned_files"]:
                try:
                    raw_plan_manifest = build_raw_manifest_from_plan(plan if isinstance(plan, dict) else {}, brief)
                    payload = _manifest_specs(raw_plan_manifest, project_id, max_files)
                    notes.append("Manifest deterministically constructed from approved plan files.")
                except Exception:
                    payload = None
            if payload is None:
                payload, manifest_calls, manifest_error = _call_with_retries(
                    llm,
                    attempts=attempts,
                    budget=manifest_budget,
                    stage="manifest",
                    target="project",
                    prompt_for=manifest_prompt,
                    accept=lambda body: _manifest_specs(body, project_id, max_files),
                    context=context,
                    retry_context=retry_context,
                )
                calls.extend(manifest_calls)
            if payload is None and (resuming_stage or bool(context.get("allow_plan_manifest_fallback"))) and brief["planned_files"]:
                fallback_raw = build_raw_manifest_from_plan(plan if isinstance(plan, dict) else {}, brief)
                try:
                    payload = _manifest_specs(fallback_raw, project_id, max_files)
                    notes.append("Manifest recovered from approved plan files during stage resume.")
                    manifest_error = None
                except Exception:
                    payload = None
            if manifest_error is not None and (manifest_error.kind in _STOP_KINDS or not manifest_error.retryable):
                fatal = manifest_error
                parse_error = True
                break
            if payload is None:
                parse_error = True
                errors.append(str(manifest_error or "Manifest request failed"))
                notes.append("Manifest was rejected and was not used as generated source.")
                break
            specs, manifest_notes = payload
            for note in manifest_notes:
                errors.append(note)
                if any(token in note for token in ("unsafe", "not allowed", "purpose is required")):
                    raw = note.split(":", 1)[0]
                    rejected_required.append(raw)
            on_disk_set = set(workspace_service.existing_files(project_id)) if feedback else set()
            known = {item["path"] for item in specs} | on_disk_set
            for spec in specs:
                spec["depends_on"] = [dep for dep in spec["depends_on"] if dep in known]
            coordinator.register_specs(specs, file_budget)
            coordinator.restore_checkpoints(
                resuming=resuming_stage,
                feedback=feedback,
                existing_file_reader=_existing_workspace_file,
                python_parses_fn=_python_parses,
            )

        single_file_repair_fn = _make_single_file_repair(context, repair_llm or llm, file_budget)
        worker_summary = coordinator.execute_tasks(
            llm=llm,
            attempts=attempts,
            brief=brief,
            feedback=feedback,
            call_with_retries_fn=_call_with_retries,
            interface_lines_fn=_interface_lines,
            existing_file_reader=_existing_workspace_file,
            content_accept_fn=_content_from_file_payload,
            recover_tail_fn=recover_leaked_json_tail,
            python_parses_fn=_python_parses,
            checkpoint_file_fn=_checkpoint_generated_file,
            should_stop_fn=lambda: _should_stop(context),
            note_progress_fn=_note_coder_progress,
            prompt_feedback_fn=_prompt_feedback,
            can_continue_json_fn=_can_continue_json,
            stop_kinds=_STOP_KINDS,
            single_file_repair_fn=single_file_repair_fn,
        )
        completed = dict(coordinator.completed_files)
        unrepaired = dict(getattr(coordinator, "unrepaired_files", {}))
        all_generated = {**unrepaired, **completed}
        calls.extend(coordinator.calls)
        coordinator.calls.clear()
        for note in coordinator.notes:
            if note not in notes:
                notes.append(note)
        for err in coordinator.errors:
            if err not in errors:
                errors.append(err)
        if coordinator.fatal is not None:
            fatal = coordinator.fatal
        if coordinator.stopped:
            stopped = True
        break

    missing = [spec["path"] for spec in specs if spec["required"] and spec["path"] not in completed]
    missing.extend(path for path in rejected_required if path not in missing)
    last_diagnostic = {}
    for call in reversed(calls):
        if isinstance(call, dict) and isinstance(call.get("diagnostic"), dict):
            last_diagnostic = call["diagnostic"]
            break
    if not worker_summary:
        worker_summary = coordinator.build_worker_summary()
    resolved_model = str(getattr(llm, "model_name", "") or get_settings().model_name)
    usage = {
        "source": getattr(llm, "name", "unknown"),
        "provider": getattr(llm, "name", "unknown"),
        "model": resolved_model,
        "generation_mode": "incremental",
        "manifest_max_output_tokens": manifest_budget,
        "file_max_output_tokens": file_budget,
        "file_retries": file_retries,
        "project_attempts": project_attempts,
        "max_workers": max_workers,
        "calls": calls,
        "worker_summary": worker_summary,
        "diagnostic": {
            **last_diagnostic,
            "generation_status": "failed" if fatal or parse_error or missing else "ok",
        },
    }
    return {
        "files": [{"path": path, "content": content} for path, content in all_generated.items()],
        "notes": notes,
        "usage": usage,
        "parse_error": parse_error,
        "missing_required": missing,
        "errors": errors,
        "fatal": fatal,
        "file_budget": file_budget,
        "stopped": stopped,
        "worker_summary": worker_summary,
        "task_manifest": worker_summary.get("tasks", []),
    }


def run_recovery_pipeline(
    project_id: str,
    *,
    user_request: str = "",
    plan: dict[str, Any] | None = None,
    unrepaired_files: dict[str, str] | None = None,
    synthesize_contract_files: bool = True,
) -> dict[str, Any]:
    """Unified recovery pipeline:
    File validation -> Import validation -> Dependency validation -> Integration validation.

    Diagnoses and repairs syntax errors, self-imports, circular imports, missing local dependencies,
    and missing required architecture files without regenerating the entire application.
    """
    from app.services.file_contracts import (
        discover_missing_local_dependencies,
        ensure_frontend_build_assets,
        required_file_contract,
        synthesize_fastapi_main,
        synthesize_missing_file,
    )
    from app.services.precheck import _all_workspace_text_files, apply_static_import_repairs, validate_generated_project

    project_dir = workspace_service.project_dir(project_id)
    project_dir.mkdir(parents=True, exist_ok=True)
    repaired_files: list[str] = []
    synthesized_files: list[str] = []
    pipeline_notes: list[str] = []

    # Stage 1: Attempt deterministic syntax repair on any unrepaired in-memory files not yet on disk
    for rel, raw_content in (unrepaired_files or {}).items():
        norm_rel = rel.replace("\\", "/").lstrip("/")
        if not norm_rel or (project_dir / norm_rel).is_file():
            continue
        candidate = raw_content
        if norm_rel.endswith(".py"):
            tail_fixed = recover_leaked_json_tail(candidate)
            if tail_fixed is not None:
                candidate = tail_fixed
            det_text, det_ok, det_actions = repair_python_syntax_deterministically(norm_rel, candidate)
            if det_ok:
                candidate = det_text
                pipeline_notes.append(f"{norm_rel}: deterministically repaired syntax ({'; '.join(det_actions)}).")
        ok, _, _ = validate_file_content(norm_rel, candidate)
        if ok:
            workspace_service.write_file(project_id, norm_rel, candidate)
            repaired_files.append(norm_rel)

    # Stage 2: Import & Static Repair (also synthesizes missing local dependencies imported by existing files)
    static_res = apply_static_import_repairs(project_dir)
    for c_path in static_res.get("changed") or []:
        if c_path not in repaired_files:
            repaired_files.append(c_path)
    pipeline_notes.extend(static_res.get("notes") or [])

    # Stage 3: Project-Type Required File Contract Validation & Synthesis
    if synthesize_contract_files:
        all_files_map = _all_workspace_text_files(project_dir)
        planned_paths = []
        if isinstance(plan, dict):
            for item in plan.get("files") or []:
                if isinstance(item, str) and item.strip():
                    planned_paths.append(item.strip())
                elif isinstance(item, dict) and str(item.get("path") or "").strip():
                    planned_paths.append(str(item["path"]).strip())
        contract_specs = required_file_contract(
            plan if isinstance(plan, dict) else {},
            user_request,
            list(all_files_map.keys()) + planned_paths,
        )
        for spec in contract_specs:
            c_path = spec["path"]
            if not spec.get("required", True):
                continue
            target = project_dir / c_path
            if target.is_file():
                continue
            synthesized = synthesize_missing_file(
                c_path,
                all_files_map,
                plan=plan if isinstance(plan, dict) else {},
                user_request=user_request,
            )
            if synthesized and validate_file_content(c_path, synthesized)[0]:
                workspace_service.write_file(project_id, c_path, synthesized)
                all_files_map[c_path] = synthesized
                synthesized_files.append(c_path)
                pipeline_notes.append(f"{c_path}: synthesized missing required architecture file ({spec.get('purpose', '')}).")

        # Also check any newly introduced local dependencies
        missing_deps = discover_missing_local_dependencies(all_files_map)
        for dep_path, dep_info in missing_deps.items():
            if (project_dir / dep_path).is_file():
                continue
            syms = set(dep_info.get("symbols") or set()) if isinstance(dep_info, dict) else set()
            synthesized = synthesize_missing_file(
                dep_path,
                all_files_map,
                plan=plan if isinstance(plan, dict) else {},
                user_request=user_request,
                imported_symbols=syms,
            )
            if synthesized and validate_file_content(dep_path, synthesized)[0]:
                workspace_service.write_file(project_id, dep_path, synthesized)
                all_files_map[dep_path] = synthesized
                synthesized_files.append(dep_path)
                pipeline_notes.append(f"{dep_path}: synthesized missing local dependency.")

        fe_assets = ensure_frontend_build_assets(project_dir)
        for fe_path in fe_assets:
            if fe_path not in synthesized_files and fe_path not in repaired_files:
                synthesized_files.append(fe_path)
                pipeline_notes.append(f"{fe_path}: ensured frontend build asset.")

        if synthesized_files:
            static_res2 = apply_static_import_repairs(project_dir)
            for c_path in static_res2.get("changed") or []:
                if c_path not in repaired_files:
                    repaired_files.append(c_path)
            pipeline_notes.extend(static_res2.get("notes") or [])

    # Stage 4: Integration & Application Import Validation
    precheck_report: dict[str, Any] = {"status": "PASS"}
    if synthesize_contract_files:
        precheck_report = validate_generated_project(project_dir)
        if precheck_report.get("status") == "FAIL":
            affected = set(precheck_report.get("affected_files") or [])
            errors_blob = " ".join(str(e) for e in precheck_report.get("errors") or [])
            # Check if backend/app/main.py or main.py is failing runtime import due to incompatible wiring
            for main_cand in ["backend/app/main.py", "backend/main.py", "main.py"]:
                main_ep = main_cand.replace("/", ".").replace(".py", "")
                is_main_failing = (
                    main_cand in affected
                    or any(main_cand in str(a) for a in affected)
                    or f"{main_cand}:" in errors_blob
                    or f"{main_ep}:" in errors_blob
                )
                if (project_dir / main_cand).is_file() and is_main_failing:
                    all_files_map = _all_workspace_text_files(project_dir)
                    rebuilt_main = synthesize_fastapi_main(
                        main_cand,
                        all_files_map,
                        plan=plan if isinstance(plan, dict) else {},
                        user_request=user_request,
                    )
                    if rebuilt_main and validate_file_content(main_cand, rebuilt_main)[0]:
                        workspace_service.write_file(project_id, main_cand, rebuilt_main)
                        if main_cand not in repaired_files:
                            repaired_files.append(main_cand)
                        pipeline_notes.append(f"{main_cand}: repaired FastAPI entrypoint to align with project models, schemas, and auth.")
                        apply_static_import_repairs(project_dir)
                        precheck_report = validate_generated_project(project_dir)
                        break

    return {
        "repaired_files": repaired_files,
        "synthesized_files": synthesized_files,
        "notes": pipeline_notes,
        "precheck": precheck_report,
        "files_on_disk": workspace_service.existing_files(project_id),
    }


class CoderAgent(BaseAgent):
    name = "coder"

    def run(self, context: dict[str, Any]) -> dict[str, Any]:
        project_id = context["project_id"]
        session_id = context.get("session_id", "")
        plan = context.get("plan") or {}
        request = context.get("user_request", "")
        feedback = context.get("feedback")
        try:
            memory = _memory_for_project(self.relevant_memory(project_id, request, session_id), project_id)
        except Exception as exc:  # noqa: BLE001
            memory = {"episodic": [], "semantic": [], "errors": [f"memory retrieval failed: {exc}"]}
        stage_role = "repair" if feedback else "coder"
        llm = resolve_agent_llm(get_llm, stage_role)
        repair_llm = resolve_agent_llm(get_llm, "repair")
        log_event(
            logger,
            "coder.provider_selected",
            run_id=context.get("run_id"),
            project_id=project_id,
            agent="coder",
            stage=stage_role,
            selected_provider=llm.name,
            selected_model=str(getattr(llm, "model_name", "") or get_settings().model_name),
            repair_provider=repair_llm.name,
            repair_model=str(getattr(repair_llm, "model_name", "") or get_settings().model_name),
        )
        files: list[dict[str, str]] = []
        notes: list[str] = []
        usage: dict[str, Any] = {}
        parse_error = False
        missing_required: list[str] = []
        extra_errors: list[str] = []
        fatal: LLMCallError | None = None
        stopped = False
        file_budget = _bounded_int(context, "coder_file_max_output_tokens", 4096, 256, 8192)
        if memory.get("errors"):
            notes.append("Memory retrieval reported an error and was not included in the coder prompt.")

        generated = _generate_real_files(llm, context, request, plan if isinstance(plan, dict) else {}, feedback, repair_llm=repair_llm)
        files = list(generated["files"])
        notes.extend(generated["notes"])
        usage = generated["usage"]
        parse_error = bool(generated["parse_error"])
        missing_required = list(generated["missing_required"])
        extra_errors = list(generated["errors"])
        fatal = generated["fatal"]
        stopped = bool(generated.get("stopped"))
        file_budget = int(generated["file_budget"])

        max_repairs = _repair_limit(context) if fatal is None else 0
        if max_repairs > 0:
            files, recovery_notes = _recover_python_files(files)
            notes.extend(recovery_notes)
        else:
            # Even when max_syntax_repairs == 0, still strip leaked trailing JSON wrapper
            stripped_files: list[dict[str, str]] = []
            for item in files:
                p_str = str(item.get("path") or "")
                c_str = str(item.get("content") if item.get("content") is not None else "")
                if p_str.endswith(".py"):
                    rec = recover_leaked_json_tail(c_str)
                    if rec is not None:
                        notes.append(f"{p_str}: removed a trailing JSON wrapper that is not valid Python")
                        c_str = rec
                stripped_files.append({"path": p_str, "content": c_str})
            files = stripped_files

        diagnostics = python_syntax_diagnostics(files)
        repairs = 0
        seen: set[tuple[str, ...]] = set()
        while diagnostics and repairs < max_repairs and not stopped:
            if _should_stop(context):
                stopped = True
                notes.append("Stopped syntax repair because the workflow was cancelled or timed out.")
                break
            broken = {item["path"] for item in diagnostics}
            signature = tuple(item["text"] for item in diagnostics) + tuple(
                item["content"] for item in files if item["path"] in broken
            )
            if signature in seen:
                notes.append("Stopped syntax repair because the same syntax error repeated.")
                break
            seen.add(signature)
            repairs += 1
            repair_target = ",".join(sorted(broken))
            try:
                repair_raw, repair_usage = repair_llm.complete(
                    CODER_REPAIR_SYSTEM,
                    _repair_prompt(diagnostics, files),
                    max_output_tokens=file_budget,
                )
                _coder_diagnostic(
                    context,
                    stage="repair",
                    target=repair_target,
                    provider=repair_llm.name,
                    budget=file_budget,
                    attempt=repairs,
                    usage=repair_usage,
                    exc=None,
                    generation_mode="incremental",
                    generation_status="ok",
                )
            except LLMCallError as exc:
                usage = {**usage, "repair": exc.usage, "repair_attempts": repairs, "diagnostic": _coder_diagnostic(
                    context,
                    stage="repair",
                    target=repair_target,
                    provider=repair_llm.name,
                    budget=file_budget,
                    attempt=repairs,
                    usage=exc.usage,
                    exc=exc,
                    generation_mode="incremental",
                    generation_status="failed",
                )}
                notes.append(str(exc))
                if exc.kind in _STOP_KINDS:
                    fatal = exc
                    break
                continue
            usage = {**usage, "repair": repair_usage, "repair_attempts": repairs}
            expected_single = next(iter(broken)) if len(broken) == 1 else ""
            repaired, repair_notes, repair_failed = _files_from_response(repair_raw, expected_path=expected_single)
            notes.extend(repair_notes)
            if repair_failed or not repaired:
                notes.append("Repair response did not contain a corrected file.")
                continue
            files = _preserve_valid_python(files, repaired)
            files, more_notes = _recover_python_files(files)
            notes.extend(more_notes)
            diagnostics = python_syntax_diagnostics(files)
        if repairs:
            usage = {**usage, "repair_attempts": repairs}

        broken_paths = {item["path"] for item in diagnostics}
        written: list[str] = []
        modified: list[str] = []
        errors = [item["text"] for item in diagnostics]
        repaired_paths = {item["path"] for item in files if item["path"] not in broken_paths}
        for err in extra_errors:
            if any(rp in err for rp in repaired_paths) and ("syntax" in err.lower() or "self-import" in err.lower()):
                continue
            if err not in errors:
                errors.append(err)
        before = set(workspace_service.existing_files(project_id))
        timed_out_run = stopped and stop_reason(str(context.get("run_id") or "")) == "timeout"
        for item in files:
            rel = str(item.get("path", "")).strip()
            content = str(item.get("content", ""))
            if not rel:
                continue
            if rel in broken_paths:
                continue
            if timed_out_run:
                if rel in before:
                    written.append(rel)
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
        if not stopped and not parse_error and fatal is None and (verified or on_disk):
            from app.services.file_contracts import infer_project_architecture

            arch = infer_project_architecture(
                plan if isinstance(plan, dict) else {},
                request,
                list(on_disk),
            )
            should_synthesize_contract = bool(
                context.get("enforce_file_contracts")
                or (
                    not diagnostics
                    and (arch["project_type"] == "fullstack" or arch["backend_layout"] == "backend_app")
                )
            )
            try:
                recovery_res = run_recovery_pipeline(
                    project_id,
                    user_request=request,
                    plan=plan if isinstance(plan, dict) else {},
                    unrepaired_files={item["path"]: item["content"] for item in files if item["path"] in broken_paths} if (max_repairs > 0 and should_synthesize_contract) else {},
                    synthesize_contract_files=should_synthesize_contract,
                )
            except Exception as exc:  # noqa: BLE001
                import traceback
                tb = traceback.format_exc()
                logger.error("run_recovery_pipeline failed: %s\n%s", exc, tb)
                notes.append(f"Recovery pipeline skipped after error: {type(exc).__name__}: {exc}")
                errors.append(f"run_recovery_pipeline: {type(exc).__name__}: {exc}")
                recovery_res = {"repaired_files": [], "synthesized_files": [], "notes": []}
            on_disk = workspace_service.existing_files(project_id)
            for changed_path in recovery_res.get("repaired_files") or []:
                if changed_path not in modified:
                    modified.append(changed_path)
                if changed_path not in verified and changed_path in on_disk:
                    verified.append(changed_path)
            for synth_path in recovery_res.get("synthesized_files") or []:
                if synth_path not in verified and synth_path in on_disk:
                    verified.append(synth_path)
            notes.extend(recovery_res.get("notes") or [])
            # Clear errors for files that are now valid and present on disk
            resolved_on_disk = {
                p for p in on_disk
                if validate_file_content(p, _existing_workspace_file(project_id, p))[0]
            }
            diagnostics = [d for d in diagnostics if d["path"] not in resolved_on_disk]
            errors = [
                e for e in errors
                if not any(
                    e.startswith(f"{rp}:") and ("syntax" in e.lower() or "self-import" in e.lower() or "required file" in e.lower())
                    for rp in resolved_on_disk
                )
            ]

        worker_summary = dict(generated.get("worker_summary") or {})
        # Synchronize worker task statuses with actual disk + validation state
        if isinstance(worker_summary.get("tasks"), list):
            for t_dict in worker_summary["tasks"]:
                if not isinstance(t_dict, dict):
                    continue
                t_path = str(t_dict.get("path") or "")
                if not t_path:
                    continue
                if t_path in on_disk and all(d["path"] != t_path for d in diagnostics):
                    if t_dict.get("status") == "failed":
                        t_dict["status"] = "completed"
                        t_dict["ui_state"] = "Completed"
                        t_dict["validation_status"] = "passed"
                        t_dict["last_error"] = ""
                elif t_dict.get("status") == "completed" and (t_path not in on_disk or any(d["path"] == t_path for d in diagnostics)):
                    t_dict["status"] = "failed"
                    t_dict["ui_state"] = "Failed"
                    t_dict["validation_status"] = "syntax_error"

        integration_test_results: dict[str, Any] | None = None
        if bool(context.get("run_coder_integration_tests")) and not stopped and not diagnostics and verified:
            from app.agents.tester import TesterAgent
            from app.services.precheck import apply_static_import_repairs

            worker_summary["integration_test_status"] = "testing"
            test_res = TesterAgent().run(
                {
                    **context,
                    "project_id": project_id,
                    "workspace": str(project_dir),
                    "generated_files": verified,
                }
            )
            integration_test_results = test_res
            if (
                test_res.get("status") == "FAIL"
                and repairs < max_repairs
                and not _should_stop(context)
            ):
                repairs += 1
                worker_summary["integration_test_status"] = "recovering"
                trace_excerpt = str(test_res.get("log") or test_res.get("cause") or "")[-1800:]
                web_ref = serpapi_service.research_for_failure(
                    trace_excerpt,
                    failure_class=str(test_res.get("failure_class") or ""),
                    run_id=str(context.get("run_id") or ""),
                    should_stop=lambda: _should_stop(context),
                )
                repair_body_dict: dict[str, Any] = {
                    "test_failure": str(test_res.get("cause") or "Integration test failed")[:400],
                    "traceback": trace_excerpt,
                    "files": [
                        {"path": item["path"], "content": item["content"][:6000]}
                        for item in files
                        if not item["path"].startswith("tests/")
                    ][:4],
                    "instruction": "Return one corrected complete file in {\"files\":[{\"path\":\"...\",\"content\":\"...\"}]} to fix this test failure.",
                }
                if web_ref.get("ok") and web_ref.get("formatted_context"):
                    repair_body_dict["untrusted_web_reference"] = web_ref["formatted_context"]
                repair_payload = json.dumps(repair_body_dict)[:12000]
                try:
                    repair_raw, _rep_usage = _complete_coder_llm(
                        repair_llm,
                        CODER_REPAIR_SYSTEM,
                        repair_payload,
                        file_budget,
                        _coder_reasoning_body(str(getattr(repair_llm, "name", "")), attempt=2, last_kind="invalid_json"),
                    )
                    repaired, rep_notes, rep_failed = _files_from_response(repair_raw)
                    notes.extend(rep_notes)
                    if not rep_failed and repaired:
                        files = _preserve_valid_python(files, repaired)
                        for r_item in files:
                            r_path = r_item["path"]
                            if validate_file_content(r_path, r_item.get("content") or "")[0]:
                                workspace_service.write_file(project_id, r_path, r_item["content"])
                                if r_path not in verified:
                                    verified.append(r_path)
                        apply_static_import_repairs(project_dir)
                        test_res = TesterAgent().run(
                            {
                                **context,
                                "project_id": project_id,
                                "workspace": str(project_dir),
                                "generated_files": verified,
                            }
                        )
                        integration_test_results = test_res
                except Exception as exc:  # noqa: BLE001
                    notes.append(f"Integration repair attempt failed: {exc}")
            worker_summary["integration_test_status"] = (
                "passed" if test_res.get("status") == "PASS" else "failed"
            )
            worker_summary["repair_attempts"] = int(worker_summary.get("repair_attempts") or 0) + repairs
        elif not stopped and verified:
            worker_summary["integration_test_status"] = "ready_for_tester"

        if not stopped and not timed_out_run:
            try:
                git_service.ensure_repo(project_dir)
                git_service.commit_all(project_dir, "coder: generated implementation")
            except Exception:
                pass

        created = bool(verified)
        required_missing = [path for path in missing_required if path not in verified and path not in on_disk]
        for path in required_missing:
            message = f"{path}: required file was not generated"
            if message not in errors:
                errors.append(message)
        detected = detect_app_type(project_dir) if created or on_disk else {}
        app_type = str(detected.get("app_type") or "unknown")
        detected_entry = (
            detected.get("entry")
            or ("backend.app.main:app" if "backend/app/main.py" in on_disk else "")
            or ("backend.main:app" if "backend/main.py" in on_disk else "")
            or ("main:app" if "main.py" in on_disk else "")
            or ("src.api:app" if "src/api.py" in on_disk else "")
        )
        generation_failed = bool(stopped or required_missing or diagnostics or parse_error or fatal or not created)
        result = {
            "agent": self.name,
            "generated_files": verified,
            "files_on_disk": on_disk,
            "files_created": verified,
            "files_modified": modified,
            "project_path": str(project_dir) if created or on_disk else "",
            "workspace": str(project_dir) if created or on_disk else "",
            "entrypoint": detected_entry,
            "run_command": f"python -m uvicorn {detected_entry or 'src.api:app'} --host 127.0.0.1 --port <assigned>",
            "test_command": "python -m pytest tests -q",
            "project_type": app_type,
            "wrote_files": created,
            "errors": errors,
            "syntax_errors": [item["text"] for item in diagnostics],
            "repair_attempts": repairs or sum(t.get("repair_attempts", 0) for t in worker_summary.get("tasks", []) if isinstance(t, dict)),
            "missing_required_files": required_missing,
            "incomplete": generation_failed,
            "stopped": stopped,
            "generation_status": "cancelled" if stopped else ("failed" if generation_failed else "ok"),
            "generation_mode": "incremental",
            "diagnostics": (usage.get("diagnostic") if isinstance(usage, dict) else None) or {
                "run_id": context.get("run_id") or "",
                "project_id": project_id,
                "generation_mode": "incremental",
                "stage": "",
                "target": "",
                "provider": llm.name,
                "model": str(getattr(llm, "model_name", "") or get_settings().model_name),
                "output_budget": file_budget,
                "finish_reason": "",
                "retry": 0,
                "exception_type": "",
                "generation_status": "failed" if generation_failed else "ok",
            },
            "notes": notes,
            "usage": usage,
            "worker_summary": worker_summary,
            "task_manifest": worker_summary.get("tasks", []),
            "integration_test_results": integration_test_results,
            "llm_provider": llm.name,
            "real_mode": True,
        }
        self.memory.store_memory(
            f"Coder wrote files: {verified}. On disk: {on_disk}. Errors: {errors}",
            project_id=project_id,
            session_id=session_id,
            agent=self.name,
            memory_type="code",
        )
        if fatal is not None:
            raise fatal
        return result


def _memory_for_project(memory: dict[str, Any], project_id: str) -> dict[str, Any]:
    """Keep repair context on this project. Drop hits that belong to another id."""
    semantic = []
    for item in memory.get("semantic") or []:
        if not isinstance(item, dict):
            continue
        owner = str((item.get("metadata") or {}).get("project_id") or "")
        if owner and owner != project_id:
            continue
        semantic.append(item)
    episodic = []
    for item in memory.get("episodic") or []:
        if isinstance(item, dict):
            owner = str(item.get("project_id") or "")
            if owner and owner != project_id:
                continue
        episodic.append(item)
    return {**memory, "semantic": semantic, "episodic": episodic}
