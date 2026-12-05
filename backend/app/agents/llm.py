from __future__ import annotations

import json
import logging
import os
import random
import re
import time as _time
from contextvars import ContextVar, Token
from typing import Any

from app.config import get_settings
from app.logging_config import log_event

logger = logging.getLogger(__name__)


PLANNER_SYSTEM = """You are the Planner Agent.
Return one complete JSON object and nothing else.

Keys:
- project_objective: one sentence
- requirements_summary: list of at most 4 short strings
- implementation_steps: list of at most 5 short strings
- files: list of at most 12 relative paths
- dependencies: list of at most 6 names
- test_strategy: list of at most 3 short strings
- acceptance_criteria: list of at most 4 short strings
- risks: list of at most 3 short strings

Rules:
- Plan only the user's request.
- For web applications, dashboards, or UI requests, plan an integrated full-stack application with user-facing frontend (e.g. static/index.html) and backend API routes.
- Do not write source code, test files, or long explanations.
- Do not repeat the same fact in multiple fields.
- Keep every string under 80 characters.
- Use an empty list when a field has no items.
- Do not explain the plan outside the JSON object.
- The JSON object must be complete and closed."""

PLANNER_RETRY_SYSTEM = """You are the Planner Agent.
The previous plan was truncated or was not valid JSON.
Return a shorter complete JSON object and nothing else.

Use the same keys: project_objective, requirements_summary, implementation_steps, files, dependencies, test_strategy, acceptance_criteria, risks.
Use at most 3 requirements, 3 steps, 4 files, and 2 items in every other list.
Keep every string under 80 characters.
Do not write source code.
The JSON object must be complete and closed."""

CODER_MANIFEST_SYSTEM = """You are the Coder Agent.
Return one compact file manifest as a complete JSON object and nothing else.

{"files":[{"path":"relative/path.py","purpose":"one short sentence","depends_on":[],"syntax_validation":true,"required":true}]}

Rules:
- Do not write source code, file contents, or tests in this response.
- Include only the files required to build and test the request.
- For web applications/dashboards, include the user-facing frontend (e.g. static/index.html) and backend API entrypoints.
- Every local module imported by another file must be listed in the manifest (for example database.py, models.py, schemas.py, auth.py, main.py, tests/test_api.py).
- Prefer shared models, application modules, and pytest files. Add README.md only with those.
- Use at most 14 files. Relative paths only. Never use absolute paths or '..'.
- depends_on lists other paths in this manifest. Tests depend on the modules they import.
- syntax_validation is true for every Python file.
- required is true for every file the project needs to run or to be tested.
- Keep every purpose under 120 characters.
- The JSON object must be complete and closed."""

CODER_MANIFEST_RETRY_SYSTEM = """You are the Coder Agent.
The previous file manifest was truncated or was not valid JSON.
Return a shorter complete JSON manifest and nothing else.

{"files":[{"path":"relative/path.py","purpose":"one short sentence","depends_on":[],"syntax_validation":true,"required":true}]}

Use the same keys: path, purpose, depends_on, syntax_validation, required.
Use at most 4 files. Do not include source code or file contents.
The JSON object must be complete and closed."""

CODER_MANIFEST_CONTINUE_SYSTEM = """You are the Coder Agent.
The previous file manifest was incomplete JSON. finish_reason stop does not make it complete.
Return the same manifest as one complete JSON object and nothing else.

{"files":[{"path":"relative/path.py","purpose":"one short sentence","depends_on":[],"syntax_validation":true,"required":true}]}

Use the same keys: path, purpose, depends_on, syntax_validation, required.
Do not include source code or file contents.
Do not add files that were not already started.
The JSON object must be complete and closed."""

CODER_FILE_SYSTEM = """You are the Coder Agent.
Return one complete JSON object for the single requested file and nothing else.

{"path":"the requested relative path","content":"complete file contents","complete":true}

Rules:
- Generate only the requested file.
- content must be the entire file, not a snippet, placeholder, or diff.
- Set complete to true only when content is the full file.
- Match the requested path exactly.
- Do not wrap the file in markdown and do not add a second file.
- Escape newlines and quotes correctly inside the JSON string.
- Never append JSON closers such as "}], to source code.
- Close every string literal in generated Python.
- If generating JSON (like package.json), use valid double quotes for keys and string values.
- Never import a module from itself (e.g. inside backend/main.py, never import from backend.main; inside tests/conftest.py, never import from tests.conftest).
- Avoid circular import cycles between modules. In backend/main.py, instantiate app = FastAPI() and register routers from submodules; never import router from backend.main.
- Never leave raise NotImplementedError(...) stubs in runtime functions.
- For JWT and password hashing in Python, prefer PyJWT (import jwt) and hashlib/hmac rather than passlib or python-jose.
- Carefully balance all parentheses (), brackets [], and braces {} on every line.
- The JSON object must be complete and closed."""

CODER_FILE_RETRY_SYSTEM = """You are the Coder Agent.
The previous file response was truncated or was not valid JSON.
Return a shorter complete JSON object for the same single file and nothing else.

{"path":"the requested relative path","content":"complete file contents","complete":true}

Rules:
- Keep the implementation small. Do not add features that were not requested.
- If generating JSON, output strictly valid double-quoted JSON.
- Never import a module from itself and avoid circular imports.
- The JSON object must be complete and closed."""

CODER_FILE_CONTINUE_SYSTEM = """You are the Coder Agent.
The previous file response was incomplete JSON. finish_reason stop does not make it complete.
Return one complete JSON object for the same single file and nothing else.

{"path":"the requested relative path","content":"complete file contents","complete":true}

Rules:
- Keep the implementation small.
- If generating JSON, output strictly valid double-quoted JSON.
- Never import a module from itself.
- The JSON object must be complete and closed."""

CODER_SYSTEM = CODER_MANIFEST_SYSTEM

CODER_REPAIR_SYSTEM = """You are the Coder Agent. A generated source or configuration file failed validation, syntax check, or import verification.

Return ONLY valid JSON:
{"files":[{"path":"relative/path","content":"complete corrected file contents"}],"notes":[]}

Rules:
- Return each corrected file in full. Do not return a diff, snippet, or placeholder.
- Fix the reported syntax error, circular import, self-import, or JSON formatting issue using the line number and details provided.
- If repairing a JSON file (such as frontend/package.json), output strictly valid JSON with standard double quotes, preserving existing required dependencies and scripts.
- Never let a module import from itself (e.g., in backend/main.py, do not import from backend.main; instantiate app = FastAPI() and register routers).
- Never introduce circular imports between modules.
- Preserve the intended behavior and architecture of the file.
- Do not wrap the response in markdown.
- Do not append JSON closers such as "}], to source code.
- Escape newlines and quotes correctly inside JSON strings.
"""
TESTER_SYSTEM = """You are the Tester Agent. Summarize executed test results.
Do not invent passing tests. Use only the provided execution log.
Return JSON: status, tests_run, tests_passed, tests_failed, errors, recommendations, log_excerpt."""

REVIEWER_SYSTEM = """You are the Reviewer Agent. Review the actual generated files and executed test results.
Return JSON: status (PASS or FAIL), code_quality, issues (list), recommendations (list), follows_plan (bool).
If files_on_disk is empty, status must be FAIL.
If tests were not executed and passed, status must be FAIL.
Do not invent files, tests, or scores."""


class LLMCallError(RuntimeError):
    """A model call that did not produce a usable completion."""

    def __init__(
        self,
        kind: str,
        message: str,
        *,
        usage: dict[str, Any] | None = None,
        retryable: bool = False,
    ) -> None:
        self.kind = kind
        self.usage = usage or {}
        self.retryable = retryable
        detail = message
        tokens = self.usage.get("completion_tokens")
        reason = self.usage.get("finish_reason")
        if tokens is not None or reason:
            detail += f" completion_tokens={tokens} finish_reason={reason}"
        super().__init__(detail)


class LLMProvider:
    def complete(
        self,
        system: str,
        user: str,
        max_output_tokens: int | None = None,
        *,
        request_extra_body: dict[str, Any] | None = None,
        model_name: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        del request_extra_body, model_name
        raise NotImplementedError

    @property
    def name(self) -> str:
        return "base"

    @property
    def model_name(self) -> str:
        return str(get_settings().model_name)


def output_token_budget(requested: int | None, *, fallback: int) -> int:
    """Clamp a completion budget to the range this application will request."""
    value = fallback if requested is None else int(requested)
    return max(256, min(value, 8192))


def finish_reason_text(value: Any) -> str:
    if value is None:
        return ""
    name = getattr(value, "name", None)
    text = str(name or value).strip().lower()
    if "." in text:
        text = text.split(".")[-1]
    return text


def is_length_limited(reason: str) -> bool:
    return reason in {"length", "max_tokens", "max_output_tokens"}


def _exception_chain(exc: BaseException) -> list[BaseException]:
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    return chain


def _safe_exception_text(exc: BaseException) -> str:
    from app.utils.security import redact_sensitive

    text = " ".join(str(exc).split())
    return redact_sensitive(text)[:300]


def _connection_detail(exc: BaseException) -> str:
    """Classify a transport failure from the exception chain. Empty when it is not one."""
    blob = " ".join(f"{type(item).__name__} {_safe_exception_text(item)}" for item in _exception_chain(exc)).lower()
    if any(token in blob for token in ("getaddrinfo", "name or service not known", "nodename nor servname", "temporary failure in name resolution")):
        return "DNS name resolution failed"
    if any(token in blob for token in ("certificate", "ssl", "tls", "handshake")):
        return "TLS certificate verification failed"
    if any(token in blob for token in ("connection refused", "winerror 10061", "errno 111")):
        return "connection refused"
    if any(token in blob for token in ("connection reset", "winerror 10054", "errno 104")):
        return "connection reset"
    names = {type(item).__name__ for item in _exception_chain(exc)}
    if names & {"APIConnectionError", "ConnectError", "NetworkError", "ReadError", "WriteError", "RemoteProtocolError"}:
        return "the provider connection failed before an HTTP response"
    return ""


def extract_retry_after(exc: Exception) -> float | None:
    """Extract retry-after delay in seconds from provider response headers, details, or message."""
    response = getattr(exc, "response", None)
    if response is not None:
        headers = getattr(response, "headers", {})
        if hasattr(headers, "get"):
            header_val = headers.get("retry-after") or headers.get("Retry-After")
            if header_val:
                try:
                    return max(0.0, float(header_val))
                except (ValueError, TypeError):
                    pass

    details = getattr(exc, "details", None)
    if isinstance(details, dict):
        err = details.get("error", {})
        det_list = err.get("details", []) if isinstance(err, dict) else []
        for d in det_list:
            if isinstance(d, dict) and "retryDelay" in d:
                raw_delay = str(d["retryDelay"]).strip()
                if raw_delay.endswith("s"):
                    raw_delay = raw_delay[:-1]
                try:
                    return max(0.0, float(raw_delay))
                except (ValueError, TypeError):
                    pass

    text = _safe_exception_text(exc)
    m = re.search(r"retryDelay['\"]?\s*:\s*['\"]?([0-9.]+)\s*s?", text, re.IGNORECASE)
    if m:
        try:
            return max(0.0, float(m.group(1)))
        except (ValueError, TypeError):
            pass

    m = re.search(r"(?:retry|try again)\s+in\s+(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:([0-9.]+)\s*s)?", text, re.IGNORECASE)
    if m and any(m.groups()):
        h = float(m.group(1) or 0)
        mins = float(m.group(2) or 0)
        s = float(m.group(3) or 0)
        total = h * 3600 + mins * 60 + s
        if total > 0:
            return total

    m = re.search(r"retry[-_ ]after[:\s]+([0-9.]+)", text, re.IGNORECASE)
    if m:
        try:
            return max(0.0, float(m.group(1)))
        except (ValueError, TypeError):
            pass

    return None


def retry_delay_seconds(exc: LLMCallError, attempt: int) -> float:
    """Bounded wait before a retry with exponential backoff and jitter. Permanent errors are not delayed."""
    if not exc.retryable or exc.kind not in {"rate_limit", "connection", "provider"}:
        return 0.0
    retry_after = None
    if isinstance(exc.usage, dict):
        retry_after = exc.usage.get("retry_after")
    if retry_after is not None:
        try:
            val = float(retry_after)
            if 0 < val <= 60.0:
                return min(30.0, val) + random.uniform(0.1, 0.5)
        except (ValueError, TypeError):
            pass
    base = min(16.0, float(0.5 * (2 ** max(0, attempt - 1))))
    jitter = random.uniform(0.1, 0.5)
    return base + jitter


_blocked_models: ContextVar[set[str] | None] = ContextVar("blocked_provider_models", default=None)


def bind_provider_attempt_scope() -> Token[set[str] | None]:
    """Start a run-scoped block list. A later run can call the provider again."""
    return _blocked_models.set(set())


def reset_provider_attempt_scope(token: Token[set[str] | None]) -> None:
    _blocked_models.reset(token)


def _remember_blocked_model(model: str) -> None:
    current = _blocked_models.get()
    if current is not None and model.strip():
        current.add(model.strip())


def provider_model_blocked(model: str) -> bool:
    current = _blocked_models.get()
    return bool(current is not None and model.strip() and model.strip() in current)


def _daily_free_quota(text: str) -> bool:
    return any(
        token in text
        for token in (
            "free-models-per-day",
            "free-model daily",
            "openrouter_free_tier_daily",
            "quota_exceeded_daily",
            "generate_requests_per_day",
            "generaterequestsperday",
            "free_tier_requests",
            "generate_content_free_tier_requests",
            "resource_exhausted",
            "exceeded your current quota",
            "quota exceeded",
            "quota_exceeded",
            "requests per day limit exceeded",
            "daily limit exceeded",
            "daily quota exceeded",
            "daily quota limit exceeded",
            "daily quota",
            "check your plan and billing details",
            "requests per day (rpd)",
            "tokens per day (tpd)",
            "requests per day",
            "tokens per day",
            "per day (rpd)",
            "per day (tpd)",
        )
    )


def _is_quota_exhaustion(text: str, retry_after: float | None = None) -> bool:
    """Determine whether a rate limit (HTTP 429) represents permanent/daily quota exhaustion."""
    if retry_after is not None and retry_after > 120.0:
        return True
    return _daily_free_quota(text)


def _credits_exhausted(text: str) -> bool:
    return any(
        token in text
        for token in (
            "insufficient credits",
            "insufficient_quota",
            "payment required",
            "requires more credits",
            "credit balance",
        )
    )


def classify_llm_exception(exc: Exception) -> LLMCallError | None:
    """Map provider exceptions.

    Authentication failures and exhausted account quotas are permanent.
    A short rate limit can be retried. A daily free-model quota cannot.
    """
    if isinstance(exc, LLMCallError):
        return exc
    name = type(exc).__name__
    text = _safe_exception_text(exc)
    lowered = text.lower()
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    try:
        status = int(status) if status is not None else None
    except (TypeError, ValueError):
        status = None
    cause = exc.__cause__ or exc.__context__
    retry_after = extract_retry_after(exc)
    usage = {
        "exception_type": name,
        "cause_type": type(cause).__name__ if cause is not None else "",
        "http_status": status,
        "safe_message": text,
    }
    if retry_after is not None:
        usage["retry_after"] = retry_after
    if name == "LengthFinishReasonError" or "length limit was reached" in lowered:
        return LLMCallError(
            "truncated",
            "The model hit its completion-token limit before the response was complete.",
            usage={**_usage_from_length_error(exc), **usage},
            retryable=True,
        )
    if name in {"AuthenticationError", "PermissionDeniedError"} or status in {401, 403}:
        return LLMCallError(
            "authentication",
            "The model provider rejected the credentials.",
            usage={**usage, "transient": False},
            retryable=False,
        )
    if status == 402 or _credits_exhausted(lowered):
        return LLMCallError(
            "credits",
            "The provider account does not have enough credits for this model. A paid model was not selected. Real mode was not simulated.",
            usage={**usage, "transient": False},
            retryable=False,
        )
    if name == "RateLimitError" or status == 429 or "resource_exhausted" in lowered:
        if _is_quota_exhaustion(lowered, retry_after):
            if "gemini" in lowered or "generativelanguage" in lowered or "generaterequestsperday" in lowered:
                msg = "The Gemini free-tier daily request quota was reached. Check your plan or wait for the quota to reset."
            elif any(t in lowered for t in ("openrouter", "openrouter_free_tier_daily", "free-models-per-day", "free-model daily")):
                msg = "The OpenRouter free-model daily limit is exhausted. Add credits or wait for the limit to reset. Real mode was not simulated."
            elif "groq" in lowered or "rpd" in lowered or "tpd" in lowered:
                msg = "The Groq daily request or token quota was reached. Check your plan or wait for the quota to reset."
            elif "cloudflare" in lowered or "workers ai" in lowered:
                msg = "The Cloudflare Workers AI daily quota limit is exhausted. Check your plan or wait for the quota to reset."
            else:
                msg = "The model provider daily quota limit is exhausted. Add credits or wait for the limit to reset."
            return LLMCallError(
                "quota",
                msg,
                usage={**usage, "transient": False},
                retryable=False,
            )
        return LLMCallError(
            "rate_limit",
            "The model provider rate limit was reached.",
            usage={**usage, "transient": True},
            retryable=True,
        )
    if "Timeout" in name or "timed out" in lowered:
        return LLMCallError(
            "timeout",
            "The model provider connection timed out.",
            usage={**usage, "transient": True},
            retryable=True,
        )
    detail = _connection_detail(exc)
    if detail:
        cause_name = usage["cause_type"]
        message = f"The model provider connection failed ({detail})."
        if cause_name:
            message += f" Cause: {cause_name}."
        return LLMCallError(
            "connection",
            message,
            usage={**usage, "transient": True, "connection_detail": detail},
            retryable=True,
        )
    if status in {404, 410} or "model not found" in lowered or "no endpoints found" in lowered or "is not a valid model" in lowered or "model has been deprecated" in lowered:
        return LLMCallError(
            "invalid_model",
            "The configured model ID was rejected or deprecated by the provider. A different model was not selected automatically.",
            usage={**usage, "transient": False},
            retryable=False,
        )
    if "context_length_exceeded" in lowered or "context length" in lowered or "maximum context" in lowered:
        return LLMCallError(
            "context_length",
            "The request exceeded the model context length.",
            usage={**usage, "transient": False},
            retryable=False,
        )
    if status == 400 or "unsupported parameter" in lowered or "invalid parameter" in lowered:
        return LLMCallError(
            "invalid_request",
            "The provider rejected the request parameters. This is not a quota error.",
            usage={**usage, "transient": False},
            retryable=False,
        )
    if status in {500, 502, 503, 504}:
        return LLMCallError(
            "provider",
            f"The model provider returned HTTP {status}.",
            usage={**usage, "transient": status != 500},
            retryable=status in {502, 503, 504},
        )
    if status is not None and status >= 400:
        return LLMCallError(
            "unknown",
            f"Provider request failed (HTTP {status}). The response was not a quota, rate-limit, or authentication error.",
            usage={**usage, "transient": False},
            retryable=False,
        )
    return None


def _usage_from_length_error(exc: Exception) -> dict[str, Any]:
    completion = getattr(exc, "completion", None)
    usage = getattr(completion, "usage", None)
    if usage is None:
        return {"finish_reason": "length"}
    return {
        "prompt_tokens": getattr(usage, "prompt_tokens", None),
        "completion_tokens": getattr(usage, "completion_tokens", None),
        "total_tokens": getattr(usage, "total_tokens", None),
        "finish_reason": "length",
    }


_OPENROUTER_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high"})
_OPENAI_EFFORTS = frozenset({"minimal", "low", "medium", "high"})
_REASONING_MODES = frozenset({"effort", "max_tokens"})


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number < 1:
        return None
    return min(number, 8192)


def _effort_text(value: Any, *, allowed: frozenset[str]) -> str:
    text = str(value).strip().lower() if value is not None else ""
    return text if text in allowed else ""


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _reasoning_from_body(body: Any) -> dict[str, Any]:
    source = _mapping(body)
    reasoning = _mapping(source.get("reasoning"))
    alias = _effort_text(source.get("reasoning_effort"), allowed=_OPENROUTER_EFFORTS)
    if alias and "effort" not in reasoning:
        reasoning["effort"] = alias
    return reasoning


def _mode_from_body(body: Any) -> str:
    mode = str(_mapping(body).get("reasoning_mode") or "").strip().lower()
    return mode if mode in _REASONING_MODES else ""


def _model_uses_reasoning_max_tokens(model_name: str, models: str) -> bool:
    selected = {item.strip() for item in (models or "").split(",") if item.strip()}
    return bool(model_name.strip()) and model_name.strip() in selected


def resolve_openrouter_reasoning(
    *,
    mode: str = "effort",
    effort: str = "low",
    max_tokens: int | None = None,
    model_name: str = "",
    max_tokens_models: str = "",
    global_extra_body: dict[str, Any] | None = None,
    request_extra_body: dict[str, Any] | None = None,
    global_reasoning_effort: str | None = None,
) -> dict[str, Any]:
    """Return one OpenRouter reasoning control.

    OpenRouter returns HTTP 400 when ``reasoning.effort`` and
    ``reasoning.max_tokens`` are both present. A request-level ``reasoning_mode``
    wins, then an explicit max-token model, then the global mode. Values for
    the selected control use the request body, then the global body, then the
    provider default. The other control is omitted.
    """
    selected = str(mode or "").strip().lower()
    if selected not in _REASONING_MODES:
        selected = "effort"
    if _model_uses_reasoning_max_tokens(model_name, max_tokens_models):
        selected = "max_tokens"
    request_mode = _mode_from_body(request_extra_body)
    if request_mode:
        selected = request_mode

    global_reasoning = _reasoning_from_body(global_extra_body)
    request_reasoning = _reasoning_from_body(request_extra_body)

    effort_value = "low"
    for candidate in (
        effort,
        global_reasoning_effort,
        global_reasoning.get("effort"),
        request_reasoning.get("effort"),
    ):
        text = _effort_text(candidate, allowed=_OPENROUTER_EFFORTS)
        if text:
            effort_value = text

    cap: int | None = None
    for candidate in (
        max_tokens,
        global_reasoning.get("max_tokens"),
        request_reasoning.get("max_tokens"),
    ):
        number = _positive_int(candidate)
        if number is not None:
            cap = number

    if selected == "max_tokens" and cap is not None:
        return {"max_tokens": cap}
    return {"effort": effort_value}


def _without_reasoning_controls(body: Any) -> dict[str, Any]:
    return {
        key: value
        for key, value in _mapping(body).items()
        if key not in {"reasoning", "reasoning_mode", "reasoning_effort"}
    }


def sanitize_chat_request(
    provider: str,
    options: dict[str, Any],
    *,
    reasoning_mode: str = "effort",
) -> dict[str, Any]:
    """Remove duplicate reasoning controls before they reach ChatOpenAI.

    ChatOpenAI copies ``reasoning_effort``, ``extra_body``, and ``model_kwargs``
    into one payload, and ``model_kwargs`` is applied last. A reasoning field
    left in any of those places can put both OpenRouter controls on the wire.
    """
    cleaned = dict(options)
    model_kwargs = _mapping(cleaned.get("model_kwargs"))
    model_kwargs.pop("reasoning", None)
    model_kwargs.pop("reasoning_effort", None)
    model_kwargs.pop("extra_body", None)
    if model_kwargs:
        cleaned["model_kwargs"] = model_kwargs
    else:
        cleaned.pop("model_kwargs", None)

    if provider != "openrouter":
        extra = _without_reasoning_controls(cleaned.get("extra_body"))
        if extra:
            cleaned["extra_body"] = extra
        else:
            cleaned.pop("extra_body", None)
        effort = _effort_text(cleaned.get("reasoning_effort"), allowed=_OPENAI_EFFORTS)
        if provider == "openai" and effort:
            cleaned["reasoning_effort"] = effort
        else:
            cleaned.pop("reasoning_effort", None)
        if provider == "cloudflare":
            # Cloudflare Workers AI OpenAI endpoint requires max_tokens in the body,
            # otherwise it ignores LangChain's max_completion_tokens and defaults to 256.
            if "extra_body" not in cleaned or not isinstance(cleaned["extra_body"], dict):
                cleaned["extra_body"] = {}
            cleaned["extra_body"]["max_tokens"] = options.get("extra_body", {}).get("max_tokens") or 4096
        return cleaned

    incoming = _mapping(cleaned.get("extra_body"))
    reasoning = _mapping(incoming.get("reasoning"))
    alias = _effort_text(cleaned.get("reasoning_effort"), allowed=_OPENROUTER_EFFORTS)
    if alias and "effort" not in reasoning:
        reasoning["effort"] = alias
    cleaned.pop("reasoning_effort", None)
    extra = _without_reasoning_controls(incoming)
    mode = reasoning_mode if reasoning_mode in _REASONING_MODES else "effort"
    cap = _positive_int(reasoning.get("max_tokens"))
    if mode == "max_tokens" and cap is not None:
        extra["reasoning"] = {"max_tokens": cap}
    else:
        effort = _effort_text(reasoning.get("effort"), allowed=_OPENROUTER_EFFORTS) or "low"
        extra["reasoning"] = {"effort": effort}
    cleaned["extra_body"] = extra
    return cleaned


def completion_body(client_options: dict[str, Any], *, max_tokens: int) -> dict[str, Any]:
    """Build the JSON body ChatOpenAI will submit for one completion.

    ChatOpenAI renames the completion budget from ``max_tokens`` to
    ``max_completion_tokens`` before the request is sent. ``model_kwargs`` is
    applied before that rename. The OpenAI SDK then shallow-merges
    ``extra_body`` over the payload. ``reasoning.max_tokens`` is a different
    field and must not replace the completion budget.
    """
    params: dict[str, Any] = {"max_tokens": max_tokens, "temperature": 0.2}
    if client_options.get("reasoning_effort"):
        params["reasoning_effort"] = client_options["reasoning_effort"]
    params.update(_mapping(client_options.get("model_kwargs")))
    if "max_tokens" in params:
        params["max_completion_tokens"] = params.pop("max_tokens")
    extra = client_options.get("extra_body")
    if isinstance(extra, dict):
        params.update(extra)
    return params


def assert_exclusive_reasoning(provider: str, body: dict[str, Any]) -> None:
    reasoning = body.get("reasoning") if isinstance(body.get("reasoning"), dict) else {}
    has_effort = "effort" in reasoning or bool(body.get("reasoning_effort"))
    has_cap = "max_tokens" in reasoning
    if provider != "openrouter":
        if has_effort and has_cap:
            raise RuntimeError("Provider request includes both reasoning.effort and reasoning.max_tokens")
        if reasoning and ("effort" in reasoning or "max_tokens" in reasoning):
            raise RuntimeError("Non-OpenRouter request includes an OpenRouter reasoning object")
        return
    if has_effort and has_cap:
        raise RuntimeError("OpenRouter request includes both reasoning.effort and reasoning.max_tokens")
    if not has_effort and not has_cap:
        raise RuntimeError("OpenRouter request is missing a reasoning control")


def json_object_mode_enabled(provider: str, model_name: str, settings: Any) -> bool:
    """Structured JSON mode is sent only when this model is known to support it.

    OpenAI and Groq chat models used here accept ``response_format``. An OpenRouter model
    does not, unless its id is listed in ``openrouter_json_object_models``.
    """
    if provider in {"openai", "groq", "cloudflare"}:
        return True
    if provider != "openrouter":
        return False
    selected = model_name.strip()
    allowed = {
        item.strip()
        for item in str(getattr(settings, "openrouter_json_object_models", "") or "").split(",")
        if item.strip()
    }
    return bool(selected) and selected in allowed


def _eligible_free_model_id(model_id: str) -> bool:
    text = model_id.strip()
    return text == "openrouter/free" or text.endswith(":free")


def _zero_price(value: Any) -> bool:
    if value is None:
        return True
    try:
        return float(value) == 0
    except (TypeError, ValueError):
        return False


def inspect_openrouter_model(model_id: str, api_key: str) -> dict[str, Any] | None:
    """Read one model from the OpenRouter catalog.

    ``None`` means the catalog could not be checked. That is not evidence that
    the model is available.
    """
    selected = model_id.strip()
    key = api_key.strip()
    if not selected or not key:
        return None
    try:
        import httpx

        with httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
            response = client.get(
                "https://openrouter.ai/api/v1/models",
                headers={"Authorization": f"Bearer {key}"},
            )
    except Exception:
        return None
    if response.status_code != 200:
        return None
    try:
        payload = response.json()
    except Exception:
        return None
    items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return None
    match = next((item for item in items if isinstance(item, dict) and item.get("id") == selected), None)
    if match is None:
        return {"id": selected, "available": False, "free": False, "compatible": False, "json_object": False}
    pricing = match.get("pricing") if isinstance(match.get("pricing"), dict) else {}
    free = _eligible_free_model_id(selected) and _zero_price(pricing.get("prompt")) and _zero_price(pricing.get("completion"))
    architecture = match.get("architecture") if isinstance(match.get("architecture"), dict) else {}
    modality = str(architecture.get("modality") or "")
    outputs = architecture.get("output_modalities") or []
    compatible = "text" in modality or not outputs or "text" in outputs
    parameters = match.get("supported_parameters") or []
    json_object = isinstance(parameters, list) and ("response_format" in parameters or "structured_outputs" in parameters)
    return {
        "id": selected,
        "available": True,
        "free": free,
        "compatible": bool(compatible),
        "json_object": bool(json_object),
    }


def assess_configured_fallback(model_id: str, settings: Any) -> dict[str, Any]:
    """Decide whether an explicitly configured free model may be called once."""
    selected = model_id.strip()
    if not _eligible_free_model_id(selected):
        return {
            "use": False,
            "checked": False,
            "reason": "The configured alternative is not an eligible free model and was not called.",
        }
    record = inspect_openrouter_model(selected, str(getattr(settings, "openrouter_api_key", "") or ""))
    if record is None:
        return {
            "use": False,
            "checked": False,
            "reason": "The alternative model's availability could not be checked, so it was not used.",
        }
    if not record.get("available"):
        return {
            "use": False,
            "checked": True,
            "reason": "The alternative model is not in the OpenRouter catalog, so it was not used.",
        }
    if not record.get("free"):
        return {
            "use": False,
            "checked": True,
            "reason": "The alternative model is not a free model. A paid model was not selected.",
        }
    if not record.get("compatible"):
        return {
            "use": False,
            "checked": True,
            "reason": "The alternative model is not a compatible chat model, so it was not used.",
        }
    return {"use": True, "checked": True, "reason": ""}


def build_openai_compatible_client_options(
    *,
    provider: str,
    system: str,
    base_url: str | None,
    output_tokens: int,
    model_name: str,
    settings: Any,
    request_extra_body: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], int | None]:
    """Client kwargs for one OpenAI-compatible completion.

    The completion budget stays in ChatOpenAI ``max_tokens``. OpenRouter
    reasoning is attached only through ``extra_body.reasoning`` after every
    other source has been reduced to one control.
    """
    options: dict[str, Any] = {}
    if base_url:
        options["base_url"] = base_url
    if "json" in (system or "").lower() and json_object_mode_enabled(provider, model_name, settings):
        options["model_kwargs"] = {"response_format": {"type": "json_object"}}

    mode = "effort"
    if provider == "openrouter":
        mode = str(getattr(settings, "openrouter_reasoning_mode", "effort") or "effort")
        reasoning = resolve_openrouter_reasoning(
            mode=mode,
            effort=str(getattr(settings, "openrouter_reasoning_effort", "low") or "low"),
            max_tokens=getattr(settings, "openrouter_reasoning_max_tokens", None),
            model_name=model_name,
            max_tokens_models=str(getattr(settings, "openrouter_reasoning_max_tokens_models", "") or ""),
            global_extra_body=getattr(settings, "openrouter_extra_body", None),
            request_extra_body=request_extra_body,
            global_reasoning_effort=getattr(settings, "openrouter_client_reasoning_effort", None),
        )
        mode = "max_tokens" if "max_tokens" in reasoning else "effort"
        extra = _without_reasoning_controls(request_extra_body)
        extra["reasoning"] = reasoning
        options["extra_body"] = extra
    elif request_extra_body:
        preserved = _without_reasoning_controls(request_extra_body)
        if preserved:
            options["extra_body"] = preserved
        # OpenAI's own control is reasoning_effort. Keep it when a caller
        # already selected that field, and do not add OpenRouter's object.
        effort = _effort_text(
            _mapping(request_extra_body).get("reasoning_effort"),
            allowed=_OPENAI_EFFORTS,
        )
        if provider == "openai" and effort:
            options["reasoning_effort"] = effort

    if provider == "cloudflare":
        extra = dict(options.get("extra_body") or {})
        extra["max_tokens"] = output_tokens
        options["extra_body"] = extra

    options = sanitize_chat_request(provider, options, reasoning_mode=mode)
    assert_exclusive_reasoning(provider, completion_body(options, max_tokens=output_tokens))
    reasoning_cap = None
    if provider == "openrouter":
        reasoning = options["extra_body"]["reasoning"]
        if "max_tokens" in reasoning:
            reasoning_cap = int(reasoning["max_tokens"])
    return options, reasoning_cap


class OpenAILLMProvider(LLMProvider):
    def __init__(self, settings: Any = None, default_model: str | None = None) -> None:
        self._settings = settings
        self._default_model = default_model

    @property
    def name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        cfg = self._settings or get_settings()
        return normalize_model_for_provider(self.name, self._default_model or cfg.model_name, cfg)

    def _connection(self, settings):
        return settings.openai_api_key, None

    def complete(
        self,
        system: str,
        user: str,
        max_output_tokens: int | None = None,
        *,
        request_extra_body: dict[str, Any] | None = None,
        model_name: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        settings = self._settings or get_settings()
        api_key, base_url = self._connection(settings)
        selected_model = (model_name or self._default_model or settings.model_name).strip()

        from langchain_openai import ChatOpenAI
        from langchain_core.messages import HumanMessage, SystemMessage

        # Strict API Credit Protection Guardrail: Direct OpenAI API calls to api.openai.com are strictly blocked
        if (
            self.name == "openai"
            or (base_url and "api.openai.com" in str(base_url).lower())
            or (base_url is None and self.name not in {"groq", "openrouter"})
        ):
            is_real_openai = (
                getattr(ChatOpenAI, "__module__", "").startswith("langchain_openai")
                and getattr(ChatOpenAI, "__name__", "") == "ChatOpenAI"
            )
            if is_real_openai:
                raise LLMCallError(
                    "invalid_request",
                    "Direct OpenAI API requests to api.openai.com are strictly forbidden by platform credit protection policy.",
                    usage={"provider": "openai", "transient": False},
                    retryable=False,
                )

        # Callers pass an explicit completion budget. A missing budget stays
        # at 4096. This value is independent of OpenRouter reasoning.max_tokens.
        fallback_tokens = 4096 if max_output_tokens is None else max_output_tokens
        max_tokens = output_token_budget(max_output_tokens, fallback=fallback_tokens)
        client_options, reasoning_cap = build_openai_compatible_client_options(
            provider=self.name,
            system=system,
            base_url=base_url,
            output_tokens=max_tokens,
            model_name=selected_model,
            settings=settings,
            request_extra_body=request_extra_body,
        )
        prov_timeout = get_provider_timeout(self.name, settings)
        llm = ChatOpenAI(
            api_key=api_key,
            model=selected_model,
            temperature=0.2,
            max_tokens=max_tokens,
            timeout=prov_timeout,
            # The Planner and Coder own bounded retries. Leaving the SDK retry
            # enabled would repeat the same connection failure before those run.
            max_retries=0,
            **client_options,
        )
        try:
            from app.services.execution import llm_heartbeat

            with llm_heartbeat():
                msg = llm.invoke(
                    [SystemMessage(content=system), HumanMessage(content=user)]
                )
        except Exception as exc:
            classified = classify_llm_exception(exc)
            # 1. Transient rate limit retry with exponential backoff and jitter (e.g. Groq 8000 TPM resets in ~2s)
            if classified and classified.kind == "rate_limit" and classified.retryable:
                retry_after = extract_retry_after(exc)
                if retry_after is None:
                    resp = getattr(exc, "response", None)
                    if resp is not None:
                        headers = getattr(resp, "headers", {})
                        reset_str = headers.get("x-ratelimit-reset-tokens") or headers.get("retry-after")
                        if reset_str:
                            try:
                                retry_after = float(str(reset_str).rstrip("s"))
                            except (ValueError, TypeError):
                                pass
                if retry_after is not None and 0.1 <= retry_after <= 4.0:
                    import random
                    jitter = random.uniform(0.15, 0.45)
                    backoff = retry_after + jitter
                    logger.info("Transient rate limit on %s; backing off for %.2fs before retry", self.name, backoff)
                    _time.sleep(backoff)
                    try:
                        with llm_heartbeat():
                            msg = llm.invoke(
                                [SystemMessage(content=system), HumanMessage(content=user)]
                            )
                        classified = None  # Succeeded on backoff retry!
                    except Exception as retry_exc:
                        exc = retry_exc
                        classified = classify_llm_exception(retry_exc)

            if (
                classified
                and classified.kind == "invalid_request"
                and ("model_kwargs" in client_options or "extra_body" in client_options)
            ):
                # Provider rejected optional request parameters (e.g. response_format or extra_body).
                # Retry once without unsupported optional arguments before failing.
                fallback_options = {
                    k: v for k, v in client_options.items()
                    if k not in {"model_kwargs", "extra_body"}
                }
                try:
                    fallback_llm = ChatOpenAI(
                        api_key=api_key,
                        model=selected_model,
                        temperature=0.2,
                        max_tokens=max_tokens,
                        timeout=prov_timeout,
                        max_retries=0,
                        **fallback_options,
                    )
                    from app.services.execution import llm_heartbeat
                    with llm_heartbeat():
                        msg = fallback_llm.invoke(
                            [SystemMessage(content=system), HumanMessage(content=user)]
                        )
                except Exception as retry_exc:
                    reclassified = classify_llm_exception(retry_exc)
                    if reclassified:
                        reclassified.usage = {
                            **reclassified.usage,
                            "provider": self.name,
                            "model": selected_model,
                            "output_budget": max_tokens,
                            "max_output_tokens": max_tokens,
                            "reasoning_budget": reasoning_cap or None,
                            "exception_type": type(retry_exc).__name__,
                        }
                        raise reclassified from retry_exc
                    raise
            elif classified:
                classified.usage = {
                    **classified.usage,
                    "provider": self.name,
                    "model": selected_model,
                    "output_budget": max_tokens,
                    "max_output_tokens": max_tokens,
                    "reasoning_budget": reasoning_cap or None,
                    "exception_type": type(exc).__name__,
                }
                raise classified from exc
            else:
                raise

        content = completion_text(msg.content)
        usage: dict[str, Any] = {
            "source": self.name,
            "provider": self.name,
            "model": selected_model,
            "max_output_tokens": max_tokens,
            "output_budget": max_tokens,
            "reasoning_budget": reasoning_cap or None,
        }
        meta = getattr(msg, "usage_metadata", None) or {}
        response_meta = getattr(msg, "response_metadata", None) or {}
        token_usage = response_meta.get("token_usage") or {}

        usage["prompt_tokens"] = (
            meta.get("input_tokens")
            if meta.get("input_tokens") is not None
            else token_usage.get("prompt_tokens")
        )
        usage["completion_tokens"] = (
            meta.get("output_tokens")
            if meta.get("output_tokens") is not None
            else token_usage.get("completion_tokens")
        )
        usage["finish_reason"] = response_meta.get("finish_reason")
        details = token_usage.get("completion_tokens_details") or {}
        if isinstance(details, dict) and details.get("reasoning_tokens") is not None:
            usage["reasoning_tokens"] = details.get("reasoning_tokens")
        usage["response_length"] = len(content)
        _raise_if_unusable_completion(content, usage)
        return content, usage


class OpenRouterLLMProvider(OpenAILLMProvider):
    @property
    def name(self) -> str:
        return "openrouter"

    def _connection(self, settings):
        return (
            settings.openrouter_api_key,
            "https://openrouter.ai/api/v1",
        )

    def complete(
        self,
        system: str,
        user: str,
        max_output_tokens: int | None = None,
        *,
        request_extra_body: dict[str, Any] | None = None,
        model_name: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        settings = self._settings or get_settings()
        selected = (model_name or self._default_model or settings.model_name).strip()
        if model_name is None and provider_model_blocked(selected):
            return self._complete_fallback(
                settings,
                system,
                user,
                max_output_tokens,
                request_extra_body,
                primary=selected,
                cause=None,
            )
        try:
            return super().complete(
                system,
                user,
                max_output_tokens,
                request_extra_body=request_extra_body,
                model_name=selected,
            )
        except LLMCallError as exc:
            if exc.kind != "quota":
                raise
            _remember_blocked_model(selected)
            if model_name is not None:
                raise
            return self._complete_fallback(
                settings,
                system,
                user,
                max_output_tokens,
                request_extra_body,
                primary=selected,
                cause=exc,
            )

    def _complete_fallback(
        self,
        settings: Any,
        system: str,
        user: str,
        max_output_tokens: int | None,
        request_extra_body: dict[str, Any] | None,
        *,
        primary: str,
        cause: LLMCallError | None,
    ) -> tuple[str, dict[str, Any]]:
        fallback = str(getattr(settings, "openrouter_fallback_free_model", "") or "").strip()
        default_msg = "The OpenRouter free-model daily limit is exhausted. Add credits or wait for the limit to reset. Real mode was not simulated."
        cause_text = str(cause).strip() if cause is not None else ""
        prefix = f"{cause_text} " if cause_text and default_msg not in cause_text else ""
        if not fallback or fallback == primary or provider_model_blocked(fallback):
            raise LLMCallError(
                "quota",
                f"{prefix}{default_msg}",
                usage={
                    "provider": self.name,
                    "model": primary,
                    "provider_call_skipped": cause is None,
                    "fallback_used": False,
                    "transient": False,
                },
                retryable=False,
            )
        decision = assess_configured_fallback(fallback, settings)
        if not decision["use"]:
            raise LLMCallError(
                "quota",
                f"{prefix}{decision['reason']}",
                usage={
                    "provider": self.name,
                    "model": primary,
                    "fallback_model": fallback,
                    "fallback_checked": decision["checked"],
                    "fallback_used": False,
                    "provider_call_skipped": cause is None,
                    "transient": False,
                },
                retryable=False,
            )
        try:
            text, usage = super().complete(
                system,
                user,
                max_output_tokens,
                request_extra_body=request_extra_body,
                model_name=fallback,
            )
        except LLMCallError as second:
            if second.kind == "quota":
                _remember_blocked_model(fallback)
            raise
        return text, {
            **usage,
            "fallback_used": True,
            "fallback_model": fallback,
            "primary_model": primary,
        }


_groq_model_cache: dict[str, tuple[float, list[str]]] = {}
_GROQ_CACHE_TTL = 300.0


def fetch_groq_available_models(api_key: str, base_url: str = "https://api.groq.com/openai/v1") -> list[str]:
    """Fetch live available model IDs from Groq. Cached for 5 minutes per key."""
    key = api_key.strip()
    if not key:
        return []
    now = _time.monotonic()
    cached = _groq_model_cache.get(key)
    if cached and (now - cached[0]) < _GROQ_CACHE_TTL:
        return cached[1]

    import httpx

    try:
        with httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
            resp = client.get(
                f"{base_url.rstrip('/')}/models",
                headers={"Authorization": f"Bearer {key}"},
            )
        if resp.status_code == 200:
            data = resp.json()
            models_list = [
                m["id"]
                for m in data.get("data", [])
                if isinstance(m, dict) and m.get("id") and m.get("active", True)
            ]
            _groq_model_cache[key] = (now, models_list)
            return models_list
    except Exception as exc:
        logger.debug("Failed to fetch Groq model list: %s", exc)
    return []


class GroqLLMProvider(OpenAILLMProvider):
    """Groq provider using the official OpenAI-compatible interface."""

    def __init__(self, settings: Any = None, default_model: str | None = None) -> None:
        super().__init__(settings=settings, default_model=default_model)

    @property
    def name(self) -> str:
        return "groq"

    def _connection(self, settings):
        return (
            getattr(settings, "groq_api_key", "") or "",
            "https://api.groq.com/openai/v1",
        )

    def complete(
        self,
        system: str,
        user: str,
        max_output_tokens: int | None = None,
        *,
        request_extra_body: dict[str, Any] | None = None,
        model_name: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        settings = self._settings or get_settings()
        api_key, base_url = self._connection(settings)
        if not api_key:
            raise LLMCallError(
                "authentication",
                "GROQ_API_KEY is not configured on the server.",
                usage={"provider": "groq", "transient": False},
                retryable=False,
            )
        selected_model = normalize_model_for_provider(
            "groq",
            model_name if model_name is not None else (self._default_model or settings.model_name),
            settings,
        )

        # Requirement 8: Verify that the selected model is actually available to the configured account.
        available = fetch_groq_available_models(api_key, base_url or "https://api.groq.com/openai/v1")
        if available and selected_model not in available:
            sample = ", ".join(sorted(available)[:8])
            raise LLMCallError(
                "invalid_model",
                f"The Groq model '{selected_model}' is not available for this account. Available models include: {sample}",
                usage={
                    "provider": "groq",
                    "model": selected_model,
                    "available_models": available,
                    "transient": False,
                },
                retryable=False,
            )

        return super().complete(
            system=system,
            user=user,
            max_output_tokens=max_output_tokens,
            request_extra_body=request_extra_body,
            model_name=selected_model,
        )


_cloudflare_model_cache: dict[str, tuple[float, list[str]]] = {}
_CLOUDFLARE_CACHE_TTL = 300.0


def fetch_cloudflare_available_models(account_id: str, api_token: str) -> list[str]:
    """Fetch live available model IDs from Cloudflare Workers AI. Cached for 5 minutes."""
    acc = account_id.strip()
    token = api_token.strip()
    if not acc or not token:
        return []
    key = f"{acc}:{token[:8]}"
    now = _time.monotonic()
    cached = _cloudflare_model_cache.get(key)
    if cached and (now - cached[0]) < _CLOUDFLARE_CACHE_TTL:
        return cached[1]

    import httpx

    try:
        with httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
            resp = client.get(
                f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/models/search",
                headers={"Authorization": f"Bearer {token}"},
            )
        if resp.status_code == 200:
            data = resp.json()
            models_list = [
                m["name"]
                for m in data.get("result", [])
                if isinstance(m, dict) and m.get("name")
            ]
            _cloudflare_model_cache[key] = (now, models_list)
            return models_list
    except Exception as exc:
        logger.debug("Failed to fetch Cloudflare model list: %s", exc)
    return []


class CloudflareLLMProvider(OpenAILLMProvider):
    """Cloudflare Workers AI provider using the official OpenAI-compatible interface."""

    def __init__(self, settings: Any = None, default_model: str | None = None) -> None:
        super().__init__(settings=settings, default_model=default_model)

    @property
    def name(self) -> str:
        return "cloudflare"

    @property
    def model_name(self) -> str:
        cfg = self._settings or get_settings()
        return normalize_model_for_provider(
            self.name,
            self._default_model or getattr(cfg, "cloudflare_default_model", None) or cfg.model_name,
            cfg,
        )

    def _connection(self, settings):
        acc = (getattr(settings, "cloudflare_account_id", "") or "").strip()
        token = (getattr(settings, "cloudflare_api_token", "") or "").strip()
        base_url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/v1" if acc else ""
        return (token, base_url)

    def complete(
        self,
        system: str,
        user: str,
        max_output_tokens: int | None = None,
        *,
        request_extra_body: dict[str, Any] | None = None,
        model_name: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        settings = self._settings or get_settings()
        api_token, base_url = self._connection(settings)
        account_id = (getattr(settings, "cloudflare_account_id", "") or "").strip()
        if not api_token or not account_id:
            raise LLMCallError(
                "authentication",
                "CLOUDFLARE_API_TOKEN or CLOUDFLARE_ACCOUNT_ID is not configured on the server.",
                usage={"provider": "cloudflare", "transient": False},
                retryable=False,
            )
        requested_model = model_name if model_name is not None else (self._default_model or getattr(settings, "cloudflare_default_model", None) or settings.model_name)
        selected_model = normalize_model_for_provider(
            "cloudflare",
            requested_model,
            settings,
        )

        available = fetch_cloudflare_available_models(account_id, api_token)
        if available and selected_model not in available:
            sample = ", ".join(sorted(available)[:8])
            raise LLMCallError(
                "invalid_model",
                f"The Cloudflare Workers AI model '{selected_model}' is not available for this account. Available models include: {sample}",
                usage={
                    "provider": "cloudflare",
                    "model": selected_model,
                    "available_models": available,
                    "transient": False,
                },
                retryable=False,
            )

        cf_budget = 256 if max_output_tokens is None else min(int(max_output_tokens), 2048)
        return super().complete(
            system=system,
            user=user,
            max_output_tokens=cf_budget,
            request_extra_body=request_extra_body,
            model_name=selected_model,
        )


def normalize_model_for_provider(provider: str, model_name: str | None, settings: Any = None) -> str:
    """Resolve a valid model ID for the target provider.

    Prevents cross-provider model slug collisions (e.g. passing 'openrouter/free'
    to Gemini or OpenAI when stage routing or authorized fallback switches providers).
    """
    cfg = settings or get_settings()
    prov = str(provider or "").strip().lower()
    raw = str(model_name or "").strip()

    if prov == "gemini":
        default_gemini = str(getattr(cfg, "gemini_default_model", "gemini-3.1-flash-lite-preview") or "gemini-3.1-flash-lite-preview").strip()
        if not raw or "/" in raw or raw.startswith(("gpt-", "o1-", "o3-", "claude-", "openrouter", "llama-", "mixtral-", "openai/", "@cf/")):
            return default_gemini
        return raw

    if prov == "openai":
        default_openai = str(getattr(cfg, "openai_default_model", "gpt-4o-mini") or "gpt-4o-mini").strip()
        if not raw or "/" in raw or raw.startswith(("gemini-", "claude-", "openrouter", "llama-", "mixtral-", "@cf/")):
            return default_openai
        return raw

    if prov == "groq":
        default_groq = str(getattr(cfg, "groq_default_model", "openai/gpt-oss-120b") or "openai/gpt-oss-120b").strip()
        if not raw or raw == "openrouter/free" or raw.startswith(("gemini-", "claude-", "openrouter", "anthropic/", "@cf/")):
            return default_groq
        if raw.startswith(("gpt-4", "gpt-3", "o1-", "o3-", "o4-")):
            return default_groq
        return raw

    if prov in {"cloudflare", "workers_ai", "workers-ai"}:
        if raw.startswith("CLOUDFLARE_DEFAULT_MODEL="):
            raw = raw.split("=", 1)[1].strip()
        raw = raw.strip("\"'")
        default_cf = str(getattr(cfg, "cloudflare_default_model", "@cf/meta/llama-3.1-8b-instruct-fp8") or "@cf/meta/llama-3.1-8b-instruct-fp8").strip()
        if default_cf.startswith("CLOUDFLARE_DEFAULT_MODEL="):
            default_cf = default_cf.split("=", 1)[1].strip()
        default_cf = default_cf.strip("\"'")
        if default_cf in {"@cf/meta/llama-3.1-8b-instruct", "llama-3.1-8b-instruct", "llama-3.1-8b"}:
            default_cf = "@cf/meta/llama-3.1-8b-instruct-fp8"

        if not raw or raw == "openrouter/free" or raw.startswith(("gemini-", "claude-", "openrouter", "anthropic/", "gpt-", "o1-", "o3-", "o4-", "openai/")):
            raw = default_cf
        if raw in {"@cf/meta/llama-3.1-8b-instruct", "llama-3.1-8b-instruct", "llama-3.1-8b"}:
            return "@cf/meta/llama-3.1-8b-instruct-fp8"
        if raw in {"@cf/meta/llama-3.3-70b-instruct", "llama-3.3-70b-instruct", "llama-3.3-70b"}:
            return "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
        if not raw.startswith("@cf/") and not raw.startswith("@hf/"):
            if "llama-3.3-70b" in raw:
                return "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
            if "llama-3.1-8b" in raw:
                return "@cf/meta/llama-3.1-8b-instruct-fp8"
            if "llama-3.1-70b" in raw:
                return "@cf/meta/llama-3.1-70b-instruct"
            if "llama-3-8b" in raw:
                return "@cf/meta/llama-3-8b-instruct"
            if "deepseek" in raw:
                return "@cf/deepseek-ai/deepseek-r1-distill-qwen-32b"
            if "mistral" in raw:
                return "@cf/mistral/mistral-7b-instruct-v0.1"
            if "qwen" in raw:
                return "@cf/qwen/qwen1.5-14b-chat-awq"
            return default_cf
        return raw

    if prov == "openrouter":
        default_or = str(getattr(cfg, "openrouter_default_model", "openrouter/free") or "openrouter/free").strip()
        return raw or default_or

    return raw or str(getattr(cfg, "model_name", "openrouter/free") or "openrouter/free").strip()


class GeminiLLMProvider(LLMProvider):
    """Google Gemini provider using the Google Gen AI SDK."""

    def __init__(self, settings: Any = None, default_model: str | None = None) -> None:
        self._settings = settings
        self._default_model = default_model

    @property
    def name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        cfg = self._settings or get_settings()
        return normalize_model_for_provider("gemini", self._default_model or cfg.model_name, cfg)

    def complete(
        self,
        system: str,
        user: str,
        max_output_tokens: int | None = None,
        *,
        request_extra_body: dict[str, Any] | None = None,
        model_name: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        del request_extra_body
        from google import genai
        from google.genai import types

        settings = self._settings or get_settings()

        if not settings.gemini_api_key.strip():
            raise LLMCallError(
                "authentication",
                "GEMINI_API_KEY is missing from the root .env file.",
                usage={"provider": "gemini", "transient": False},
                retryable=False,
            )

        selected_model = normalize_model_for_provider(
            "gemini",
            model_name if model_name is not None else (self._default_model or settings.model_name),
            settings,
        )
        if provider_model_blocked(f"gemini:{selected_model}") or (
            model_name is None and provider_model_blocked(selected_model)
        ):
            raise LLMCallError(
                "quota",
                f"Gemini model {selected_model} is blocked for this run after a permanent quota or authentication error.",
                usage={
                    "provider": "gemini",
                    "model": selected_model,
                    "provider_call_skipped": True,
                    "transient": False,
                },
                retryable=False,
            )

        import inspect

        client_kwargs: dict[str, Any] = {"api_key": settings.gemini_api_key.strip()}
        parameters = inspect.signature(genai.Client).parameters
        accepts_timeout = "http_options" in parameters or any(
            item.kind is inspect.Parameter.VAR_KEYWORD for item in parameters.values()
        )
        if accepts_timeout:
            client_kwargs["http_options"] = types.HttpOptions(
                timeout=int(get_provider_timeout("gemini", settings) * 1000)
            )
        client = genai.Client(**client_kwargs)

        budget = output_token_budget(max_output_tokens, fallback=4096)
        config_kwargs: dict[str, Any] = {
            "system_instruction": system,
            "temperature": 0.2,
            "max_output_tokens": budget,
            "response_mime_type": "application/json",
        }
        if "lite" not in selected_model and hasattr(types, "ThinkingConfig") and any(
            selected_model.startswith(prefix) for prefix in ("gemini-2.5", "gemini-3", "models/gemini-2.5", "models/gemini-3")
        ):
            try:
                config_kwargs["thinking_config"] = {
                    "thinking_budget": min(256, max(64, budget // 6))
                }
            except Exception:
                pass
        try:
            from app.services.execution import llm_heartbeat

            with llm_heartbeat():
                response = client.models.generate_content(
                    model=selected_model,
                    contents=user,
                    config=types.GenerateContentConfig(**config_kwargs),
                )
        except Exception as exc:
            classified = classify_llm_exception(exc)
            if classified:
                classified.usage = {
                    **classified.usage,
                    "provider": "gemini",
                    "model": selected_model,
                    "output_budget": budget,
                    "max_output_tokens": budget,
                    "exception_type": type(exc).__name__,
                }
                if classified.kind in {"authentication", "quota", "credits"}:
                    _remember_blocked_model(f"gemini:{selected_model}")
                    _remember_blocked_model(selected_model)
                    _remember_blocked_model("gemini")
                raise classified from exc
            raise

        reason = _gemini_finish_reason(response)
        usage: dict[str, Any] = {
            "source": "gemini",
            "provider": "gemini",
            "model": selected_model,
            "prompt_tokens": None,
            "completion_tokens": None,
            "finish_reason": reason,
            "max_output_tokens": budget,
            "output_budget": budget,
        }
        if is_length_limited(reason):
            raise LLMCallError(
                "truncated",
                "The model hit its completion-token limit before the response was complete.",
                usage=usage,
                retryable=True,
            )
        try:
            result = response.text
        except Exception as exc:
            classified = classify_llm_exception(exc)
            if classified:
                classified.usage = {**classified.usage, "provider": "gemini", "model": selected_model}
                raise classified from exc
            raise LLMCallError(
                "provider",
                "The model provider did not return readable response text.",
                usage=usage,
                retryable=False,
            ) from exc

        if not result:
            raise LLMCallError(
                "empty",
                "The model returned an empty response.",
                usage=usage,
                retryable=True,
            )

        metadata = getattr(response, "usage_metadata", None)

        if metadata is not None:
            usage["prompt_tokens"] = getattr(
                metadata, "prompt_token_count", None
            )
            usage["completion_tokens"] = getattr(
                metadata, "candidates_token_count", None
            )
            thoughts = getattr(metadata, "thoughts_token_count", None)
            if thoughts is not None:
                usage["reasoning_tokens"] = thoughts

        usage["response_length"] = len(result)
        return result, usage


class UnconfiguredLLMProvider(LLMProvider):
    def __init__(self, provider_name: str = "unconfigured", reason: str = "") -> None:
        self._provider_name = provider_name or "unconfigured"
        self._reason = reason

    @property
    def name(self) -> str:
        return "unconfigured"

    def complete(
        self,
        system: str,
        user: str,
        max_output_tokens: int | None = None,
        *,
        request_extra_body: dict[str, Any] | None = None,
        model_name: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        del system, user, max_output_tokens, request_extra_body, model_name
        message = (
            self._reason
            or "The model provider is not configured. Add the provider API key on the server. "
            "The workflow was not simulated."
        )
        raise LLMCallError(
            "authentication",
            message,
            usage={"provider": self._provider_name, "transient": False},
            retryable=False,
        )


import threading as _threading
import time as _time

_STAGE_CONFIG_MAP: dict[str, tuple[str, str]] = {
    "planner": ("planner_llm_provider", "planner_model_name"),
    "planning": ("planner_llm_provider", "planner_model_name"),
    "coder": ("coder_llm_provider", "coder_model_name"),
    "code_generation": ("coder_llm_provider", "coder_model_name"),
    "diagnosis": ("diagnosis_llm_provider", "diagnosis_model_name"),
    "error_diagnosis": ("diagnosis_llm_provider", "diagnosis_model_name"),
    "repair": ("repair_llm_provider", "repair_model_name"),
    "code_repair": ("repair_llm_provider", "repair_model_name"),
    "reviewer": ("reviewer_llm_provider", "reviewer_model_name"),
    "code_review": ("reviewer_llm_provider", "reviewer_model_name"),
}

_CANONICAL_STAGE_NAMES: dict[str, str] = {
    "planner": "planner",
    "planning": "planner",
    "coder": "coder",
    "code_generation": "coder",
    "manifest": "coder",
    "file": "coder",
    "worker": "coder",
    "diagnosis": "diagnosis",
    "error_diagnosis": "diagnosis",
    "repair": "repair",
    "code_repair": "repair",
    "reviewer": "reviewer",
    "code_review": "reviewer",
}

_usage_lock = _threading.Lock()
_stage_usage_stats: dict[str, dict[str, Any]] = {}
_llm_semaphore_lock = _threading.Lock()
_llm_semaphore_limit = 4
_llm_semaphore = _threading.BoundedSemaphore(4)


def _get_llm_semaphore(max_concurrent: int) -> _threading.BoundedSemaphore:
    global _llm_semaphore_limit, _llm_semaphore
    limit = max(1, int(max_concurrent or 4))
    with _llm_semaphore_lock:
        if limit != _llm_semaphore_limit:
            _llm_semaphore_limit = limit
            _llm_semaphore = _threading.BoundedSemaphore(limit)
        return _llm_semaphore


PROVIDER_TIMEOUTS: dict[str, float] = {
    "gemini": 65.0,
    "groq": 35.0,
    "cloudflare": 25.0,  # Strict 25s bound prevents 90s queue hangs on Cloudflare free tier
    "openrouter": 35.0,
    "openai": 45.0,
    "default": 35.0,
}


def get_provider_timeout(provider: str, settings: Any = None) -> float:
    p = str(provider or "").strip().lower()
    cfg = settings or get_settings()
    custom = getattr(cfg, f"{p}_request_timeout", None)
    if custom is not None:
        try:
            return max(5.0, float(custom))
        except (ValueError, TypeError):
            pass
    return PROVIDER_TIMEOUTS.get(p, float(getattr(cfg, "llm_request_timeout", 35) or 35))


_PROVIDER_SEMAPHORES: dict[str, _threading.BoundedSemaphore] = {}
_PROVIDER_SEMAPHORE_LIMITS: dict[str, int] = {}
_PROVIDER_SEMAPHORE_LOCK = _threading.Lock()


def _get_provider_semaphore(provider: str, max_concurrent: int | None = None) -> _threading.BoundedSemaphore:
    p = str(provider or "default").strip().lower()
    # Calibrated concurrency caps per provider:
    # - gemini: 4 (1,000,000 TPM budget supports parallel workers)
    # - groq: 2 (8,000 TPM budget requires throttling to prevent 429 bursts)
    # - cloudflare: 2 (free tier concurrency)
    # - openrouter: 2 (free tier concurrency)
    default_limits = {
        "gemini": 4,
        "groq": 2,
        "cloudflare": 2,
        "openrouter": 2,
    }
    limit = max(1, int(max_concurrent or default_limits.get(p, 3)))
    with _PROVIDER_SEMAPHORE_LOCK:
        if _PROVIDER_SEMAPHORE_LIMITS.get(p) != limit or p not in _PROVIDER_SEMAPHORES:
            _PROVIDER_SEMAPHORE_LIMITS[p] = limit
            _PROVIDER_SEMAPHORES[p] = _threading.BoundedSemaphore(limit)
        return _PROVIDER_SEMAPHORES[p]


def record_stage_llm_usage(
    *,
    stage: str,
    provider: str,
    model: str,
    latency_ms: int,
    usage: dict[str, Any] | None = None,
    error: LLMCallError | None = None,
    fallback_used: bool = False,
) -> None:
    """Record per-stage LLM provider usage, latency, tokens, and errors."""
    canonical = _CANONICAL_STAGE_NAMES.get(str(stage or "").strip().lower(), str(stage or "default").strip().lower() or "default")
    usage_dict = usage or {}
    p_tokens = int(usage_dict.get("prompt_tokens") or 0)
    c_tokens = int(usage_dict.get("completion_tokens") or 0)
    with _usage_lock:
        entry = _stage_usage_stats.setdefault(
            canonical,
            {
                "stage": canonical,
                "calls": 0,
                "successes": 0,
                "errors": 0,
                "fallback_calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_latency_ms": 0,
                "last_provider": "",
                "last_model": "",
                "last_error_kind": "",
                "providers_used": {},
            },
        )
        entry["calls"] += 1
        entry["total_latency_ms"] += max(0, int(latency_ms))
        entry["prompt_tokens"] += p_tokens
        entry["completion_tokens"] += c_tokens
        entry["last_provider"] = provider
        entry["last_model"] = model
        if fallback_used:
            entry["fallback_calls"] += 1
        prov_map = entry["providers_used"]
        prov_key = f"{provider}:{model}" if model else provider
        prov_map[prov_key] = prov_map.get(prov_key, 0) + 1
        if error is not None:
            entry["errors"] += 1
            entry["last_error_kind"] = error.kind
        else:
            entry["successes"] += 1


def get_stage_llm_usage_stats() -> dict[str, dict[str, Any]]:
    """Return a snapshot of per-stage LLM usage metrics."""
    with _usage_lock:
        return {
            stage: {
                **data,
                "providers_used": dict(data.get("providers_used", {})),
            }
            for stage, data in _stage_usage_stats.items()
        }


def reset_stage_llm_usage_stats() -> None:
    """Reset per-stage usage statistics (used by tests)."""
    with _usage_lock:
        _stage_usage_stats.clear()


def _instantiate_concrete_provider(
    provider_name: str,
    settings: Any = None,
    default_model: str | None = None,
) -> LLMProvider:
    cfg = settings or get_settings()
    prov = str(provider_name or "").strip().lower()
    if prov == "serpapi":
        raise LLMCallError(
            "invalid_request",
            "SerpApi is a dedicated web search service and cannot be used as an LLM or code-generation provider.",
            usage={"provider": "serpapi", "transient": False},
            retryable=False,
        )
    if prov == "gemini":
        if str(getattr(cfg, "gemini_api_key", "") or "").strip():
            return GeminiLLMProvider(settings=cfg, default_model=default_model)
        return UnconfiguredLLMProvider("gemini", "GEMINI_API_KEY is not configured on the server.")
    if prov == "openrouter":
        if str(getattr(cfg, "openrouter_api_key", "") or "").strip():
            return OpenRouterLLMProvider(settings=cfg, default_model=default_model)
        return UnconfiguredLLMProvider("openrouter", "OPENROUTER_API_KEY is not configured on the server.")
    if prov == "openai":
        if str(getattr(cfg, "openai_api_key", "") or "").strip():
            return OpenAILLMProvider(settings=cfg, default_model=default_model)
        return UnconfiguredLLMProvider("openai", "OPENAI_API_KEY is not configured on the server.")
    if prov == "groq":
        if str(getattr(cfg, "groq_api_key", "") or "").strip():
            return GroqLLMProvider(settings=cfg, default_model=default_model)
        return UnconfiguredLLMProvider("groq", "GROQ_API_KEY is not configured on the server.")
    if prov in {"cloudflare", "workers_ai", "workers-ai"}:
        has_token = bool(str(getattr(cfg, "cloudflare_api_token", "") or "").strip())
        has_account = bool(str(getattr(cfg, "cloudflare_account_id", "") or "").strip())
        if has_token and has_account:
            return CloudflareLLMProvider(settings=cfg, default_model=default_model)
        missing = []
        if not has_token:
            missing.append("CLOUDFLARE_API_TOKEN")
        if not has_account:
            missing.append("CLOUDFLARE_ACCOUNT_ID")
        return UnconfiguredLLMProvider(
            "cloudflare",
            f"{' and '.join(missing)} not configured on the server.",
        )
    return UnconfiguredLLMProvider(prov or "unconfigured")


def resolve_stage_route(stage: str | None = None, settings: Any = None) -> dict[str, Any]:
    """Determine primary and optional authorized fallback provider/model for a workflow stage."""
    cfg = settings or get_settings()
    raw_stage = str(stage or "").strip().lower()
    canonical_stage = _CANONICAL_STAGE_NAMES.get(raw_stage, raw_stage or "default")
    global_provider = str(getattr(cfg, "llm_provider", "openrouter") or "openrouter").strip().lower()
    global_model = str(getattr(cfg, "model_name", "openrouter/free") or "openrouter/free").strip()

    stage_provider = ""
    stage_model = ""
    if raw_stage in _STAGE_CONFIG_MAP:
        p_attr, m_attr = _STAGE_CONFIG_MAP[raw_stage]
        stage_provider = str(getattr(cfg, p_attr, "") or "").strip().lower()
        stage_model = str(getattr(cfg, m_attr, "") or "").strip()

    primary_provider = stage_provider or global_provider
    if primary_provider == "serpapi":
        raise LLMCallError(
            "invalid_request",
            "SerpApi is a dedicated web search service and cannot be configured as an LLM provider.",
            usage={"provider": "serpapi", "stage": canonical_stage, "transient": False},
            retryable=False,
        )

    if stage_model:
        primary_model = normalize_model_for_provider(primary_provider, stage_model, cfg)
    elif primary_provider == global_provider:
        primary_model = normalize_model_for_provider(primary_provider, global_model, cfg)
    else:
        primary_model = normalize_model_for_provider(primary_provider, None, cfg)

    fallback_provider = str(getattr(cfg, "fallback_llm_provider", "") or "").strip().lower()
    fallback_model_raw = str(getattr(cfg, "fallback_model_name", "") or "").strip()
    tertiary_provider = str(getattr(cfg, "tertiary_llm_provider", "") or "").strip().lower()
    tertiary_model_raw = str(getattr(cfg, "tertiary_model_name", "") or "").strip()
    quaternary_provider = str(getattr(cfg, "quaternary_llm_provider", "") or "").strip().lower()
    quaternary_model_raw = str(getattr(cfg, "quaternary_model_name", "") or "").strip()
    allow_fallback = bool(getattr(cfg, "llm_allow_provider_fallback", False))

    if fallback_provider == "serpapi":
        fallback_provider = ""
    if tertiary_provider == "serpapi":
        tertiary_provider = ""
    if quaternary_provider == "serpapi":
        quaternary_provider = ""

    fallback_model = (
        normalize_model_for_provider(fallback_provider, fallback_model_raw or None, cfg)
        if fallback_provider
        else ""
    )
    tertiary_model = (
        normalize_model_for_provider(tertiary_provider, tertiary_model_raw or None, cfg)
        if tertiary_provider
        else ""
    )
    quaternary_model = (
        normalize_model_for_provider(quaternary_provider, quaternary_model_raw or None, cfg)
        if quaternary_provider
        else ""
    )

    fallback_chain: list[tuple[str, str]] = []
    if allow_fallback:
        has_key_fn = getattr(cfg, "provider_key_present", lambda _: True)
        for p, m in [
            (fallback_provider, fallback_model),
            (tertiary_provider, tertiary_model),
            (quaternary_provider, quaternary_model),
        ]:
            if p and p != "openai" and p != primary_provider and not any(cand[0] == p for cand in fallback_chain):
                if has_key_fn(p):
                    fallback_chain.append((p, m))

    primary_configured = bool(cfg.provider_key_present(primary_provider)) if hasattr(cfg, "provider_key_present") else False
    distinct_fallback = bool(fallback_provider and fallback_provider != "openai" and fallback_provider != primary_provider)
    effective_fb_provider = fallback_provider if fallback_provider != "openai" else (fallback_chain[0][0] if fallback_chain else "")
    effective_fb_model = fallback_model if fallback_provider != "openai" else (fallback_chain[0][1] if fallback_chain else "")
    fallback_configured = bool(
        allow_fallback
        and (
            (distinct_fallback and (cfg.provider_key_present(fallback_provider) if hasattr(cfg, "provider_key_present") else False))
            or bool(fallback_chain)
        )
    )

    return {
        "stage": canonical_stage,
        "primary_provider": primary_provider,
        "primary_model": primary_model,
        "primary_configured": primary_configured,
        "stage_override_active": bool(stage_provider or stage_model),
        "fallback_provider": effective_fb_provider if allow_fallback else "",
        "fallback_model": effective_fb_model if allow_fallback else "",
        "fallback_authorized": allow_fallback,
        "fallback_configured": fallback_configured,
        "fallback_chain": fallback_chain if allow_fallback else [],
        "tertiary_provider": tertiary_provider if allow_fallback else "",
        "tertiary_model": tertiary_model if allow_fallback else "",
        "quaternary_provider": quaternary_provider if allow_fallback else "",
        "quaternary_model": quaternary_model if allow_fallback else "",
    }


def get_all_stage_routes(settings: Any = None) -> dict[str, dict[str, Any]]:
    """Return resolved routing table for all 5 workflow stages."""
    cfg = settings or get_settings()
    routes: dict[str, dict[str, Any]] = {}
    for stage_name in ("planner", "coder", "diagnosis", "repair", "reviewer"):
        try:
            routes[stage_name] = resolve_stage_route(stage_name, cfg)
        except LLMCallError as exc:
            routes[stage_name] = {
                "stage": stage_name,
                "error": str(exc),
                "primary_provider": "invalid",
                "primary_model": "",
                "primary_configured": False,
            }
    return routes


class RoutedLLMProvider(LLMProvider):
    """Stage-aware LLM router enforcing primary selection, run-scoped blocklisting,
    concurrency caps, usage tracking, and explicitly authorized secondary fallback.
    """

    def __init__(self, stage: str | None = None, settings: Any = None) -> None:
        self._stage = _CANONICAL_STAGE_NAMES.get(str(stage or "").strip().lower(), str(stage or "default").strip().lower() or "default")
        self._settings = settings

    @property
    def stage(self) -> str:
        return self._stage

    @property
    def name(self) -> str:
        cfg = self._settings or get_settings()
        route = resolve_stage_route(self._stage, cfg)
        primary_name = route["primary_provider"]
        primary_model = route["primary_model"]
        primary_key = f"{primary_name}:{primary_model}"
        is_blocked = provider_model_blocked(primary_key) or (
            primary_name == "openrouter" and provider_model_blocked(primary_model)
        )
        if is_blocked and route["fallback_configured"]:
            fb = _instantiate_concrete_provider(route["fallback_provider"], cfg, route["fallback_model"])
            return fb.name
        primary = _instantiate_concrete_provider(primary_name, cfg, primary_model)
        return primary.name

    @property
    def model_name(self) -> str:
        cfg = self._settings or get_settings()
        route = resolve_stage_route(self._stage, cfg)
        primary_name = route["primary_provider"]
        primary_model = route["primary_model"]
        primary_key = f"{primary_name}:{primary_model}"
        is_blocked = provider_model_blocked(primary_key) or (
            primary_name == "openrouter" and provider_model_blocked(primary_model)
        )
        if is_blocked and route["fallback_configured"]:
            return str(route["fallback_model"])
        return str(primary_model)

    def complete(
        self,
        system: str,
        user: str,
        max_output_tokens: int | None = None,
        *,
        request_extra_body: dict[str, Any] | None = None,
        model_name: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        from app.logging_config import log_event

        cfg = self._settings or get_settings()
        route = resolve_stage_route(self._stage, cfg)
        primary_provider_name = route["primary_provider"]
        primary_model = (
            normalize_model_for_provider(primary_provider_name, model_name, cfg)
            if model_name
            else route["primary_model"]
        )
        primary_key = f"{primary_provider_name}:{primary_model}"

        semaphore = _get_provider_semaphore(primary_provider_name, getattr(cfg, "llm_max_concurrent_requests", None))
        timeout_sec = get_provider_timeout(primary_provider_name, cfg)
        acquired = semaphore.acquire(timeout=timeout_sec)
        if not acquired:
            err = LLMCallError(
                "timeout",
                f"Timed out waiting for {primary_provider_name} concurrency slot.",
                usage={"provider": primary_provider_name, "model": primary_model, "stage": self._stage},
                retryable=True,
            )
            record_stage_llm_usage(
                stage=self._stage,
                provider=primary_provider_name,
                model=primary_model,
                latency_ms=0,
                error=err,
            )
            if route["fallback_configured"]:
                return self._call_fallback(
                    cfg=cfg,
                    route=route,
                    system=system,
                    user=user,
                    max_output_tokens=max_output_tokens,
                    request_extra_body=request_extra_body,
                    primary_model=primary_model,
                    cause=err,
                )
            raise err

        try:
            # Check if primary provider+model is already blocklisted in this run
            is_primary_blocked = (
                provider_model_blocked(primary_key)
                or provider_model_blocked(primary_model)
                or provider_model_blocked(primary_provider_name)
                or (primary_provider_name == "openrouter" and provider_model_blocked(primary_model))
            )
            if is_primary_blocked and not (
                primary_provider_name == "openrouter"
                and str(getattr(cfg, "openrouter_fallback_free_model", "") or "").strip()
            ):
                if route["fallback_configured"]:
                    log_event(
                        logger,
                        "llm.stage_route",
                        stage=self._stage,
                        selected_provider=route["fallback_provider"],
                        selected_model=route["fallback_model"],
                        primary_provider=primary_provider_name,
                        primary_model=primary_model,
                        fallback_authorized=route["fallback_authorized"],
                        fallback_decision="fallback_after_primary_blocked",
                    )
                    return self._call_fallback(
                        cfg=cfg,
                        route=route,
                        system=system,
                        user=user,
                        max_output_tokens=max_output_tokens,
                        request_extra_body=request_extra_body,
                        primary_model=primary_model,
                        cause=None,
                    )
                err = LLMCallError(
                    "quota",
                    f"Provider {primary_provider_name} ({primary_model}) is blocked for this run after a permanent quota or authentication error.",
                    usage={
                        "provider": primary_provider_name,
                        "model": primary_model,
                        "stage": self._stage,
                        "provider_call_skipped": True,
                        "fallback_used": False,
                        "transient": False,
                    },
                    retryable=False,
                )
                record_stage_llm_usage(
                    stage=self._stage,
                    provider=primary_provider_name,
                    model=primary_model,
                    latency_ms=0,
                    usage=err.usage,
                    error=err,
                )
                raise err

            log_event(
                logger,
                "llm.stage_route",
                stage=self._stage,
                selected_provider=primary_provider_name,
                selected_model=primary_model,
                stage_override_active=route["stage_override_active"],
                fallback_provider=route["fallback_provider"],
                fallback_model=route["fallback_model"],
                fallback_authorized=route["fallback_authorized"],
                fallback_configured=route["fallback_configured"],
                fallback_decision="primary",
            )
            primary_provider = _instantiate_concrete_provider(primary_provider_name, cfg, primary_model)
            started = _time.monotonic()
            try:
                # For OpenRouter when no stage-specific model override was set, pass model_name=None
                # so OpenRouterLLMProvider's internal free-model fallback logic continues to work seamlessly.
                pass_model = (
                    None
                    if (
                        primary_provider_name == "openrouter"
                        and model_name is None
                        and not route["stage_override_active"]
                    )
                    else primary_model
                )
                text, usage = primary_provider.complete(
                    system,
                    user,
                    max_output_tokens,
                    request_extra_body=request_extra_body,
                    model_name=pass_model,
                )
                elapsed_ms = int((_time.monotonic() - started) * 1000)
                enriched_usage = {
                    **(usage or {}),
                    "stage": self._stage,
                    "provider": (usage or {}).get("provider") or primary_provider_name,
                    "model": (usage or {}).get("model") or primary_model,
                    "latency_ms": elapsed_ms,
                    "fallback_used": bool((usage or {}).get("fallback_used", False)),
                }
                record_stage_llm_usage(
                    stage=self._stage,
                    provider=enriched_usage["provider"],
                    model=enriched_usage["model"],
                    latency_ms=elapsed_ms,
                    usage=enriched_usage,
                    fallback_used=enriched_usage["fallback_used"],
                )
                return text, enriched_usage
            except LLMCallError as exc:
                elapsed_ms = int((_time.monotonic() - started) * 1000)
                exc.usage = {
                    **(exc.usage or {}),
                    "stage": self._stage,
                    "provider": (exc.usage or {}).get("provider") or primary_provider_name,
                    "model": (exc.usage or {}).get("model") or primary_model,
                    "latency_ms": elapsed_ms,
                }
                record_stage_llm_usage(
                    stage=self._stage,
                    provider=primary_provider_name,
                    model=primary_model,
                    latency_ms=elapsed_ms,
                    usage=exc.usage,
                    error=exc,
                )
                if exc.kind in {"authentication", "quota", "credits"}:
                    _remember_blocked_model(primary_key)
                    _remember_blocked_model(primary_model)
                    _remember_blocked_model(primary_provider_name)

                if route["fallback_configured"] and exc.kind in {
                    "quota",
                    "rate_limit",
                    "timeout",
                    "connection",
                    "provider",
                    "authentication",
                    "credits",
                    "invalid_request",
                    "invalid_model",
                }:
                    log_event(
                        logger,
                        "llm.fallback_triggered",
                        stage=self._stage,
                        primary_provider=primary_provider_name,
                        primary_model=primary_model,
                        fallback_provider=route["fallback_provider"],
                        fallback_model=route["fallback_model"],
                        reason=exc.kind,
                    )
                    return self._call_fallback(
                        cfg=cfg,
                        route=route,
                        system=system,
                        user=user,
                        max_output_tokens=max_output_tokens,
                        request_extra_body=request_extra_body,
                        primary_model=primary_model,
                        cause=exc,
                    )
                raise
        finally:
            semaphore.release()

    def _call_fallback(
        self,
        *,
        cfg: Any,
        route: dict[str, Any],
        system: str,
        user: str,
        max_output_tokens: int | None,
        request_extra_body: dict[str, Any] | None,
        primary_model: str,
        cause: LLMCallError | None,
    ) -> tuple[str, dict[str, Any]]:
        chain: list[tuple[str, str]] = list(route.get("fallback_chain") or [])
        if not chain:
            fb_p = route.get("fallback_provider")
            fb_m = route.get("fallback_model")
            if fb_p:
                chain = [(fb_p, fb_m)]

        if not chain:
            if cause is not None:
                raise cause
            raise LLMCallError(
                "quota",
                f"No valid fallback provider configured for {route['primary_provider']}.",
                usage={"provider": route["primary_provider"], "stage": self._stage, "fallback_used": False},
                retryable=False,
            )

        last_error = cause
        for fb_provider_name, fb_model in chain:
            fb_key = f"{fb_provider_name}:{fb_model}"
            if (
                not fb_provider_name
                or fb_provider_name == "openai"
                or fb_provider_name == route["primary_provider"]
                or provider_model_blocked(fb_key)
                or provider_model_blocked(fb_provider_name)
            ):
                continue

            fb_semaphore = _get_provider_semaphore(fb_provider_name, getattr(cfg, "llm_max_concurrent_requests", None))
            fb_timeout = get_provider_timeout(fb_provider_name, cfg)
            acquired = fb_semaphore.acquire(timeout=fb_timeout)
            if not acquired:
                continue

            try:
                log_event(
                    logger,
                    "llm.fallback_attempt",
                    stage=self._stage,
                    primary_provider=route["primary_provider"],
                    fallback_provider=fb_provider_name,
                    fallback_model=fb_model,
                )
                fb_provider = _instantiate_concrete_provider(fb_provider_name, cfg, fb_model)
                started = _time.monotonic()
                try:
                    text, usage = fb_provider.complete(
                        system,
                        user,
                        max_output_tokens,
                        request_extra_body=request_extra_body,
                        model_name=fb_model,
                    )
                    elapsed_ms = int((_time.monotonic() - started) * 1000)
                    enriched_usage = {
                        **(usage or {}),
                        "stage": self._stage,
                        "provider": fb_provider_name,
                        "model": fb_model,
                        "latency_ms": elapsed_ms,
                        "fallback_used": True,
                        "fallback_provider": fb_provider_name,
                        "fallback_model": fb_model,
                        "primary_provider": route["primary_provider"],
                        "primary_model": primary_model,
                    }
                    record_stage_llm_usage(
                        stage=self._stage,
                        provider=fb_provider_name,
                        model=fb_model,
                        latency_ms=elapsed_ms,
                        usage=enriched_usage,
                        fallback_used=True,
                    )
                    return text, enriched_usage
                except LLMCallError as fb_exc:
                    elapsed_ms = int((_time.monotonic() - started) * 1000)
                    if fb_exc.kind in {"authentication", "quota", "credits"}:
                        _remember_blocked_model(fb_key)
                        _remember_blocked_model(fb_provider_name)
                    fb_exc.usage = {
                        **(fb_exc.usage or {}),
                        "stage": self._stage,
                        "provider": fb_provider_name,
                        "model": fb_model,
                        "primary_provider": route["primary_provider"],
                        "primary_model": primary_model,
                        "fallback_attempted": True,
                        "fallback_used": False,
                        "latency_ms": elapsed_ms,
                    }
                    record_stage_llm_usage(
                        stage=self._stage,
                        provider=fb_provider_name,
                        model=fb_model,
                        latency_ms=elapsed_ms,
                        usage=fb_exc.usage,
                        error=fb_exc,
                        fallback_used=True,
                    )
                    last_error = fb_exc
                    continue
            finally:
                fb_semaphore.release()

        if last_error is not None:
            raise last_error
        raise LLMCallError(
            "quota",
            f"Both primary ({route['primary_provider']}) and fallback ({route.get('fallback_provider', 'fallback')}) providers are blocked or identical for this run.",
            usage={
                "provider": route.get("fallback_provider", "fallback"),
                "stage": self._stage,
                "fallback_used": False,
                "transient": False,
            },
            retryable=False,
        )


def get_llm(stage: str | None = None) -> LLMProvider:
    """Return the configured LLM provider (or stage-aware RoutedLLMProvider when stage is specified).

    There is no simulated fallback.
    """
    settings = get_settings()
    if stage is not None:
        return RoutedLLMProvider(stage=stage)

    # Check if global fallback is enabled
    if getattr(settings, "llm_allow_provider_fallback", False) and str(getattr(settings, "fallback_llm_provider", "") or "").strip():
        return RoutedLLMProvider(stage="default")

    provider = settings.llm_provider.strip().lower()
    return _instantiate_concrete_provider(provider, settings)


_UNPATCHED_GET_LLM = get_llm


def resolve_agent_llm(get_llm_fn: Any, stage: str) -> LLMProvider:
    """Resolve an LLM provider for a workflow stage while remaining compatible with 0-arg test monkeypatches."""
    # If get_llm_fn is the unpatched original get_llm, always use RoutedLLMProvider for stage-level tracking & routing
    if get_llm_fn is _UNPATCHED_GET_LLM:
        return RoutedLLMProvider(stage=stage)
    # Otherwise a test or caller supplied a custom factory (e.g. lambda: FakeLLM() or conftest._provider).
    try:
        return get_llm_fn(stage)
    except TypeError:
        return get_llm_fn()


_FENCE_START = re.compile(r"^```[A-Za-z0-9_-]*\s*")


def _presentation_fence_body(text: str) -> str | None:
    """Return the body of a surrounding markdown fence.

    Quotes, brackets, and backslashes inside the body are left untouched.
    """
    stripped = text.strip()
    if not stripped.startswith("```"):
        return None
    body = _FENCE_START.sub("", stripped, count=1)
    closing = body.rfind("```")
    if closing >= 0:
        body = body[:closing]
    return body.strip()


def _load_json_object(candidate: str) -> dict[str, Any] | None:
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict):
        return data
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(candidate[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


class IncompleteJSONError(ValueError):
    """The response started a JSON object and did not finish it."""


def completion_text(content: Any) -> str:
    """Read assistant text. Reasoning blocks are not treated as the answer."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
                continue
            if not isinstance(block, dict):
                continue
            kind = str(block.get("type") or "").lower()
            if kind in {"reasoning", "thinking"}:
                continue
            text = block.get("text")
            if isinstance(text, str) and kind in {"", "text", "output_text"}:
                parts.append(text)
        return "".join(parts)
    return "" if content is None else str(content)


def _unclosed_object(candidate: str) -> bool:
    body = candidate.strip()
    if body.startswith("```"):
        fenced = _presentation_fence_body(body)
        if not fenced:
            return False
        body = fenced.strip()
    if not body.startswith("{"):
        return False
    try:
        json.loads(body)
    except json.JSONDecodeError as exc:
        message = exc.msg.lower()
        return "unterminated" in message or exc.pos >= max(0, len(body) - 1)
    return False


_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.I | re.S)


def _without_think_blocks(text: str) -> str:
    return _THINK_BLOCK.sub("", text).strip()


def _complete_json_objects(text: str) -> list[dict[str, Any]]:
    """Return every complete top-level object. Nested objects stay inside their parent."""
    decoder = json.JSONDecoder()
    found: list[dict[str, Any]] = []
    index = 0
    length = len(text)
    while index < length:
        start = text.find("{", index)
        if start < 0:
            break
        try:
            value, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            index = start + 1
            continue
        if isinstance(value, dict):
            found.append(value)
        index = max(end, start + 1)
    return found


def parse_complete_json_object(text: str) -> dict[str, Any]:
    """Accept one complete JSON object.

    A markdown fence may surround the object, and other prose may sit beside
    that one object. Thinking blocks are ignored. A truncated object is
    rejected, as are two or more top-level objects. ``finish_reason`` is not
    consulted.
    """
    raw = _without_think_blocks(text or "")
    if not raw:
        raise ValueError("Model returned an empty response")
    candidates = [raw]
    fenced = _presentation_fence_body(raw)
    if fenced and fenced not in candidates:
        candidates.append(fenced)
    saw_unclosed = False
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            saw_unclosed = saw_unclosed or _unclosed_object(candidate)
            continue
        if isinstance(data, str):
            nested = data.strip()
            if nested.startswith("{"):
                try:
                    data = json.loads(nested)
                except json.JSONDecodeError:
                    if _unclosed_object(nested):
                        saw_unclosed = True
                    continue
        if isinstance(data, dict):
            return data
    if saw_unclosed:
        raise IncompleteJSONError("Model returned incomplete JSON")
    objects = _complete_json_objects(fenced or raw)
    if len(objects) == 1:
        return objects[0]
    raise ValueError("Model did not return complete JSON")


def _raise_if_unusable_completion(content: str, usage: dict[str, Any]) -> None:
    reason = finish_reason_text(usage.get("finish_reason"))
    if is_length_limited(reason):
        raise LLMCallError(
            "truncated",
            "The model hit its completion-token limit before the response was complete.",
            usage=usage,
            retryable=True,
        )
    if not content.strip():
        raise LLMCallError(
            "empty",
            "The model returned an empty response.",
            usage=usage,
            retryable=True,
        )


def _gemini_finish_reason(response: Any) -> str:
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        prompt_feedback = getattr(response, "prompt_feedback", None)
        return finish_reason_text(getattr(prompt_feedback, "block_reason", None))
    return finish_reason_text(getattr(candidates[0], "finish_reason", None))


def parse_json_payload(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    candidates = [raw] if raw else []
    fenced = _presentation_fence_body(raw) if raw else None
    if fenced and fenced not in candidates:
        candidates.append(fenced)
    for candidate in candidates:
        parsed = _load_json_object(candidate)
        if parsed is not None:
            return parsed
    raise ValueError("Model did not return valid JSON")

