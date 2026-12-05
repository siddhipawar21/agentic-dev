import os
import json
import pytest
from unittest.mock import MagicMock, patch

from app.config import Settings
from app.agents.llm import (
    RoutedLLMProvider,
    LLMCallError,
    bind_provider_attempt_scope,
    reset_provider_attempt_scope,
    resolve_stage_route,
)
from app.agents.coder import (
    CoderAgent,
    _call_with_retries,
    _manifest_specs,
    _generate_real_files,
)
from app.agents.coder_coordinator import CoderCoordinator


@pytest.fixture(autouse=True)
def clean_llm_state():
    token = bind_provider_attempt_scope()
    yield
    reset_provider_attempt_scope(token)


def _make_test_settings(**kwargs):
    default_vals = {
        "llm_provider": "groq",
        "model_name": "openai/gpt-oss-120b",
        "coder_llm_provider": "groq",
        "coder_model_name": "openai/gpt-oss-120b",
        "fallback_llm_provider": "cloudflare",
        "fallback_model_name": "@cf/meta/llama-3.1-8b-instruct-fp8",
        "llm_allow_provider_fallback": True,
        "groq_api_key": "gsk_test_groq_key_12345",
        "cloudflare_account_id": "cf_account_12345",
        "cloudflare_api_token": "cf_token_12345",
        "cloudflare_default_model": "@cf/meta/llama-3.1-8b-instruct-fp8",
    }
    default_vals.update(kwargs)
    return Settings(**default_vals)


# 1. Groq succeeds normally
def test_groq_succeeds_normally(monkeypatch):
    settings = _make_test_settings()
    router = RoutedLLMProvider(stage="coder", settings=settings)

    mock_groq = MagicMock()
    mock_groq.name = "groq"
    mock_groq.complete.return_value = (
        '{"files": [{"path": "backend/main.py", "purpose": "entrypoint", "depends_on": [], "syntax_validation": true, "required": true}]}',
        {"provider": "groq", "model": "openai/gpt-oss-120b", "prompt_tokens": 100, "completion_tokens": 50},
    )

    with patch("app.agents.llm._instantiate_concrete_provider") as mock_inst:
        mock_inst.return_value = mock_groq
        text, usage = router.complete("system prompt", "user prompt")

    assert "backend/main.py" in text
    assert usage["provider"] == "groq"
    assert usage["fallback_used"] is False
    assert mock_groq.complete.call_count == 1


# 2. Groq quota exhaustion triggers Cloudflare fallback
def test_groq_quota_triggers_cloudflare_fallback(monkeypatch):
    settings = _make_test_settings()
    router = RoutedLLMProvider(stage="coder", settings=settings)

    mock_groq = MagicMock()
    mock_groq.name = "groq"
    quota_err = LLMCallError(
        "quota",
        "Rate limit reached for model openai/gpt-oss-120b on tokens per day (TPD): Limit 200000, Used 199997",
        usage={"http_status": 429, "provider": "groq"},
        retryable=False,
    )
    mock_groq.complete.side_effect = quota_err

    mock_cf = MagicMock()
    mock_cf.name = "cloudflare"
    mock_cf.complete.return_value = (
        '{"status": "ok", "generated_by": "cloudflare"}',
        {"provider": "cloudflare", "model": "@cf/meta/llama-3.1-8b-instruct-fp8", "prompt_tokens": 120, "completion_tokens": 60},
    )

    def side_effect(provider_name, cfg, model=None):
        if provider_name == "groq":
            return mock_groq
        if provider_name == "cloudflare":
            return mock_cf
        raise ValueError(f"Unexpected provider {provider_name}")

    with patch("app.agents.llm._instantiate_concrete_provider", side_effect=side_effect):
        text, usage = router.complete("system prompt", "user prompt")

    assert "generated_by" in text
    assert usage["fallback_used"] is True
    assert usage["provider"] == "cloudflare"
    assert usage["model"] == "@cf/meta/llama-3.1-8b-instruct-fp8"


# 3. Manifest generation succeeds through Cloudflare after Groq quota exhaustion
def test_manifest_generation_succeeds_through_cloudflare_after_groq_quota(monkeypatch):
    settings = _make_test_settings()
    router = RoutedLLMProvider(stage="coder", settings=settings)

    mock_groq = MagicMock()
    mock_groq.name = "groq"
    mock_groq.complete.side_effect = LLMCallError(
        "quota",
        "The Groq daily request or token quota was reached. Check your plan or wait for the quota to reset.",
        usage={"http_status": 429, "provider": "groq"},
        retryable=False,
    )

    valid_manifest_json = json.dumps({
        "files": [
            {"path": "backend/main.py", "purpose": "FastAPI entry", "depends_on": [], "syntax_validation": True, "required": True},
            {"path": "frontend/pages/dashboard.tsx", "purpose": "Patient dashboard", "depends_on": [], "syntax_validation": False, "required": True},
        ]
    })
    mock_cf = MagicMock()
    mock_cf.name = "cloudflare"
    mock_cf.complete.return_value = (
        valid_manifest_json,
        {"provider": "cloudflare", "model": "@cf/meta/llama-3.1-8b-instruct-fp8", "prompt_tokens": 150, "completion_tokens": 80},
    )

    def side_effect(provider_name, cfg, model=None):
        if provider_name == "groq":
            return mock_groq
        return mock_cf

    with patch("app.agents.llm._instantiate_concrete_provider", side_effect=side_effect):
        manifest_payload, calls, last_err = _call_with_retries(
            router,
            attempts=2,
            budget=2048,
            stage="manifest",
            target="project",
            prompt_for=lambda attempt: ("sys", "user"),
            accept=lambda body: _manifest_specs(body, "proj-test", 8),
            context={"project_id": "proj-test"},
        )

    assert last_err is None
    assert manifest_payload is not None
    specs, errors = manifest_payload
    assert len(specs) == 2
    paths = [s["path"] for s in specs]
    assert "backend/main.py" in paths
    assert "frontend/pages/dashboard.tsx" in paths


# 4. Coding workers use the configured fallback
def test_coding_workers_use_fallback(monkeypatch, tmp_path):
    settings = _make_test_settings()
    router = RoutedLLMProvider(stage="coder", settings=settings)

    # First call to Groq raises quota
    mock_groq = MagicMock()
    mock_groq.name = "groq"
    mock_groq.complete.side_effect = LLMCallError(
        "quota",
        "The Groq daily request or token quota was reached.",
        usage={"http_status": 429, "provider": "groq"},
        retryable=False,
    )

    mock_cf = MagicMock()
    mock_cf.name = "cloudflare"

    def cf_complete(system, user, max_output_tokens=None, **kwargs):
        # Determine path from user prompt
        try:
            data = json.loads(user)
            target_path = data.get("path", "file.py")
        except Exception:
            target_path = "file.py"
        if target_path.endswith(".py"):
            content = f"# Content for {target_path}\nclass Item:\n    pass\n"
        else:
            content = f"// Content for {target_path}\nexport default function Page() {{ return null; }}\n"
        file_body = json.dumps({"path": target_path, "content": content})
        return file_body, {"provider": "cloudflare", "model": "@cf/meta/llama-3.1-8b-instruct-fp8"}

    mock_cf.complete.side_effect = cf_complete

    def side_effect(provider_name, cfg, model=None):
        if provider_name == "groq":
            return mock_groq
        return mock_cf

    with patch("app.agents.llm._instantiate_concrete_provider", side_effect=side_effect):
        coordinator = CoderCoordinator(
            project_id="proj-worker-test",
            context={"project_id": "proj-worker-test"},
            max_workers=2,
            stage_budget_seconds=30.0,
            task_timeout_seconds=10.0,
            checkpoint_reserve_seconds=2.0,
        )
        specs = [
            {"path": "backend/models.py", "purpose": "models", "depends_on": [], "syntax_validation": True, "required": True},
            {"path": "frontend/pages/dashboard.tsx", "purpose": "dashboard", "depends_on": [], "syntax_validation": False, "required": True},
        ]
        coordinator.register_specs(specs, 2048)

        # Call with retries function that uses our router
        from app.agents.coder import _call_with_retries, _content_from_file_payload

        summary = coordinator.execute_tasks(
            llm=router,
            attempts=1,
            brief={"objective": "HealthSync", "requirements": [], "steps": []},
            feedback=None,
            call_with_retries_fn=_call_with_retries,
            interface_lines_fn=lambda p, c: [],
            existing_file_reader=lambda pid, p: "",
            content_accept_fn=_content_from_file_payload,
            recover_tail_fn=lambda c: None,
            python_parses_fn=lambda c: True,
            checkpoint_file_fn=lambda pid, p, c: None,
            should_stop_fn=lambda: False,
            note_progress_fn=lambda ctx, m: None,
            prompt_feedback_fn=lambda f: "",
            can_continue_json_fn=lambda e: False,
            stop_kinds={"authentication", "quota", "credits", "invalid_request", "invalid_model"},
        )

    assert coordinator.fatal is None
    assert "backend/models.py" in coordinator.completed_files
    assert "frontend/pages/dashboard.tsx" in coordinator.completed_files
    assert coordinator.tasks["backend/models.py"].status == "completed"
    assert coordinator.tasks["frontend/pages/dashboard.tsx"].status == "completed"


# 5. Cloudflare authentication errors produce a clear error rather than an infinite retry
def test_cloudflare_auth_error_fails_clearly_without_infinite_retry(monkeypatch):
    settings = _make_test_settings()
    router = RoutedLLMProvider(stage="coder", settings=settings)

    mock_groq = MagicMock()
    mock_groq.name = "groq"
    mock_groq.complete.side_effect = LLMCallError(
        "quota",
        "Groq quota exceeded",
        usage={"http_status": 429, "provider": "groq"},
        retryable=False,
    )

    mock_cf = MagicMock()
    mock_cf.name = "cloudflare"
    mock_cf.complete.side_effect = LLMCallError(
        "authentication",
        "Cloudflare Workers AI rejected credentials: HTTP 401 Unauthorized",
        usage={"http_status": 401, "provider": "cloudflare"},
        retryable=False,
    )

    def side_effect(provider_name, cfg, model=None):
        if provider_name == "groq":
            return mock_groq
        return mock_cf

    with patch("app.agents.llm._instantiate_concrete_provider", side_effect=side_effect):
        payload, calls, last_err = _call_with_retries(
            router,
            attempts=3,  # even with 3 attempts requested, it should fail immediately
            budget=2048,
            stage="file",
            target="frontend/pages/dashboard.tsx",
            prompt_for=lambda attempt: ("sys", "user"),
            context={"project_id": "proj-auth-test"},
        )

    assert payload is None
    assert last_err is not None
    assert last_err.kind == "authentication"
    assert last_err.retryable is False
    assert len(calls) == 1  # Did NOT loop 3 times


# 6. Both providers failing produces an honest failure status
def test_both_providers_failing_produces_honest_failure(monkeypatch):
    settings = _make_test_settings()
    router = RoutedLLMProvider(stage="coder", settings=settings)

    mock_groq = MagicMock()
    mock_groq.name = "groq"
    mock_groq.complete.side_effect = LLMCallError(
        "quota",
        "Groq daily quota exhausted",
        usage={"http_status": 429, "provider": "groq"},
        retryable=False,
    )

    mock_cf = MagicMock()
    mock_cf.name = "cloudflare"
    mock_cf.complete.side_effect = LLMCallError(
        "quota",
        "Cloudflare daily limit exhausted",
        usage={"http_status": 429, "provider": "cloudflare"},
        retryable=False,
    )

    def side_effect(provider_name, cfg, model=None):
        if provider_name == "groq":
            return mock_groq
        return mock_cf

    with patch("app.agents.llm._instantiate_concrete_provider", side_effect=side_effect):
        with pytest.raises(LLMCallError) as exc_info:
            router.complete("sys", "user")

    assert exc_info.value.kind == "quota"
    assert "Cloudflare" in str(exc_info.value) or "Both" in str(exc_info.value)


# 7. Existing successful checkpoints and generated files are preserved
def test_existing_checkpoints_preserved_on_recovery(monkeypatch, tmp_path):
    settings = _make_test_settings()
    router = RoutedLLMProvider(stage="coder", settings=settings)

    existing_files_store = {
        "backend/models.py": "class Patient:\n    id: int\n    name: str\n",
        "backend/routers/patient.py": "from fastapi import APIRouter\nrouter = APIRouter()\n",
    }

    coordinator = CoderCoordinator(
        project_id="proj-checkpoint-test",
        context={"project_id": "proj-checkpoint-test", "resume_from_checkpoint": True},
        max_workers=2,
    )
    specs = [
        {"path": "backend/models.py", "purpose": "patient models", "depends_on": [], "syntax_validation": True, "required": True},
        {"path": "backend/routers/patient.py", "purpose": "patient router", "depends_on": ["backend/models.py"], "syntax_validation": True, "required": True},
        {"path": "frontend/pages/dashboard.tsx", "purpose": "dashboard", "depends_on": [], "syntax_validation": False, "required": True},
    ]
    coordinator.register_specs(specs, 2048)

    # Restore checkpoints from existing valid files
    coordinator.restore_checkpoints(
        resuming=True,
        feedback=None,
        existing_file_reader=lambda pid, path: existing_files_store.get(path, ""),
        python_parses_fn=lambda content: True,
    )

    # Assert checkpoints were recognized and restored
    assert coordinator.tasks["backend/models.py"].status == "completed"
    assert coordinator.tasks["backend/models.py"].reused_from_checkpoint is True
    assert coordinator.tasks["backend/routers/patient.py"].status == "completed"
    assert coordinator.tasks["backend/routers/patient.py"].reused_from_checkpoint is True

    # The missing/failed file remains pending
    assert coordinator.tasks["frontend/pages/dashboard.tsx"].status == "pending"
    assert coordinator.completed_files["backend/models.py"] == existing_files_store["backend/models.py"]

    # Now execute tasks with Cloudflare fallback - only dashboard.tsx should be generated
    mock_cf = MagicMock()
    mock_cf.name = "cloudflare"
    mock_cf.complete.return_value = (
        json.dumps({"path": "frontend/pages/dashboard.tsx", "content": "export default function Dashboard() { return null; }"}),
        {"provider": "cloudflare", "model": "@cf/meta/llama-3.1-8b-instruct-fp8"},
    )

    from app.agents.coder import _call_with_retries, _content_from_file_payload

    with patch("app.agents.llm._instantiate_concrete_provider", return_value=mock_cf):
        coordinator.execute_tasks(
            llm=router,
            attempts=1,
            brief={"objective": "Recovery", "requirements": [], "steps": []},
            feedback=None,
            call_with_retries_fn=_call_with_retries,
            interface_lines_fn=lambda p, c: [],
            existing_file_reader=lambda pid, p: existing_files_store.get(p, ""),
            content_accept_fn=_content_from_file_payload,
            recover_tail_fn=lambda c: None,
            python_parses_fn=lambda c: True,
            checkpoint_file_fn=lambda pid, p, c: None,
            should_stop_fn=lambda: False,
            note_progress_fn=lambda ctx, m: None,
            prompt_feedback_fn=lambda f: "",
            can_continue_json_fn=lambda e: False,
            stop_kinds={"authentication", "quota", "credits"},
        )

    # Check that existing files were preserved verbatim
    assert coordinator.completed_files["backend/models.py"] == existing_files_store["backend/models.py"]
    assert coordinator.completed_files["backend/routers/patient.py"] == existing_files_store["backend/routers/patient.py"]
    # And dashboard was completed
    assert coordinator.tasks["frontend/pages/dashboard.tsx"].status == "completed"
    assert "Dashboard" in coordinator.completed_files["frontend/pages/dashboard.tsx"]
