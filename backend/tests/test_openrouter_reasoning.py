"""OpenRouter reasoning controls. No live provider calls."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from langchain_openai import ChatOpenAI

from app.agents.llm import (
    PLANNER_SYSTEM,
    REVIEWER_SYSTEM,
    CODER_FILE_SYSTEM,
    CODER_MANIFEST_SYSTEM,
    OpenAILLMProvider,
    OpenRouterLLMProvider,
    assert_exclusive_reasoning,
    build_openai_compatible_client_options,
    completion_body,
    resolve_openrouter_reasoning,
    sanitize_chat_request,
)
from app.agents.planner import PlannerAgent
from app.config import Settings


VALID_PLAN = {
    "project_objective": "Build a small task API.",
    "requirements_summary": ["Create a task", "List tasks"],
    "implementation_steps": ["Add the API module", "Cover it with pytest"],
    "files": ["src/api.py", "tests/test_main.py"],
    "dependencies": ["fastapi", "pytest"],
    "test_strategy": ["Test the happy path and a missing task"],
    "acceptance_criteria": ["Pytest passes", "The health route returns ok"],
    "risks": ["The generated file must stay within the syntax checker"],
}


def _settings(**overrides) -> SimpleNamespace:
    values = {
        "openai_api_key": "test-openai",
        "gemini_api_key": "test-gemini",
        "openrouter_api_key": "test-openrouter",
        "model_name": "openrouter/free",
        "openrouter_reasoning_mode": "effort",
        "openrouter_reasoning_effort": "low",
        "openrouter_reasoning_max_tokens": 256,
        "openrouter_reasoning_max_tokens_models": "",
        "openrouter_extra_body": None,
        "openrouter_client_reasoning_effort": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _options(settings, *, output_tokens: int, system: str = PLANNER_SYSTEM, request_extra_body=None, provider: str = "openrouter"):
    return build_openai_compatible_client_options(
        provider=provider,
        system=system,
        base_url="https://openrouter.ai/api/v1" if provider == "openrouter" else None,
        output_tokens=output_tokens,
        model_name=settings.model_name,
        settings=settings,
        request_extra_body=request_extra_body,
    )


def _sdk_body(client_options: dict, *, max_tokens: int, model: str) -> dict:
    llm = ChatOpenAI(
        api_key="test-key",
        model=model,
        temperature=0.2,
        max_tokens=max_tokens,
        max_retries=0,
        **client_options,
    )
    params = dict(llm._default_params)
    body = {key: value for key, value in params.items() if key != "extra_body"}
    extra = params.get("extra_body") or {}
    if isinstance(extra, dict):
        body.update(extra)
    return body


def _assert_openrouter_body(body: dict, *, reasoning: dict, completion_tokens: int) -> None:
    assert body["reasoning"] == reasoning
    assert body["max_completion_tokens"] == completion_tokens
    assert "max_tokens" not in body
    present = [key for key in ("effort", "max_tokens") if key in body["reasoning"]]
    assert present == list(reasoning)
    assert "reasoning_effort" not in body
    if "effort" in reasoning:
        assert "max_tokens" not in reasoning
    else:
        assert "effort" not in reasoning


class _Message:
    def __init__(self, content: str) -> None:
        self.content = content
        self.usage_metadata = {"input_tokens": 11, "output_tokens": 23}
        self.response_metadata = {
            "finish_reason": "stop",
            "token_usage": {"prompt_tokens": 11, "completion_tokens": 23},
        }


def _install_recorder(monkeypatch, content: str) -> list[dict]:
    captured: list[dict] = []

    class _Recorder:
        def __init__(self, **kwargs) -> None:
            captured.append(kwargs)

        def invoke(self, messages):
            del messages
            return _Message(content)

    monkeypatch.setattr("langchain_openai.ChatOpenAI", _Recorder)
    return captured


def test_configured_defaults_keep_effort_and_separate_output_budgets():
    fields = Settings.model_fields
    assert fields["openrouter_reasoning_mode"].default == "effort"
    assert fields["openrouter_reasoning_effort"].default == "low"
    assert fields["openrouter_reasoning_max_tokens"].default == 256
    assert fields["planner_max_output_tokens"].default == 4096
    assert fields["coder_manifest_max_output_tokens"].default == 2048
    assert fields["coder_file_max_output_tokens"].default == 4096


def test_openrouter_effort_request_omits_reasoning_max_tokens():
    settings = _settings()
    options, cap = _options(settings, output_tokens=2048)
    body = _sdk_body(options, max_tokens=2048, model=settings.model_name)
    _assert_openrouter_body(body, reasoning={"effort": "low"}, completion_tokens=2048)
    assert cap is None
    assert options["extra_body"] == {"reasoning": {"effort": "low"}}
    assert "reasoning_effort" not in options
    assert completion_body(options, max_tokens=2048)["reasoning"] == {"effort": "low"}


def test_openrouter_max_tokens_mode_omits_reasoning_effort():
    settings = _settings(openrouter_reasoning_mode="max_tokens", openrouter_reasoning_max_tokens=128)
    options, cap = _options(settings, output_tokens=4096, system=CODER_FILE_SYSTEM)
    body = _sdk_body(options, max_tokens=4096, model=settings.model_name)
    _assert_openrouter_body(body, reasoning={"max_tokens": 128}, completion_tokens=4096)
    assert cap == 128
    assert "effort" not in body["reasoning"]
    assert "reasoning_effort" not in options


def test_model_specific_max_tokens_stays_off_the_effort_default():
    settings = _settings(
        model_name="anthropic/claude-thinking",
        openrouter_reasoning_max_tokens_models="anthropic/claude-thinking, other/model",
        openrouter_reasoning_max_tokens=192,
    )
    listed, listed_cap = _options(settings, output_tokens=2048)
    other_settings = _settings(model_name="openrouter/free", openrouter_reasoning_max_tokens_models=settings.openrouter_reasoning_max_tokens_models)
    plain, plain_cap = _options(other_settings, output_tokens=2048)
    assert listed["extra_body"]["reasoning"] == {"max_tokens": 192}
    assert listed_cap == 192
    assert "effort" not in listed["extra_body"]["reasoning"]
    assert plain["extra_body"]["reasoning"] == {"effort": "low"}
    assert plain_cap is None


def test_global_and_request_controls_collapse_to_one_field():
    settings = _settings(
        openrouter_reasoning_mode="effort",
        openrouter_reasoning_effort="low",
        openrouter_reasoning_max_tokens=256,
        openrouter_client_reasoning_effort="high",
        openrouter_extra_body={
            "reasoning": {"effort": "medium", "max_tokens": 100},
            "reasoning_effort": "minimal",
        },
    )
    request = {"reasoning": {"effort": "low", "max_tokens": 512}, "reasoning_mode": "effort"}
    options, cap = _options(settings, output_tokens=2048, request_extra_body=request)
    body = _sdk_body(options, max_tokens=2048, model=settings.model_name)
    _assert_openrouter_body(body, reasoning={"effort": "low"}, completion_tokens=2048)
    assert cap is None

    max_token_request = {"reasoning": {"effort": "high", "max_tokens": 64}, "reasoning_mode": "max_tokens"}
    max_options, max_cap = _options(settings, output_tokens=2048, request_extra_body=max_token_request)
    max_body = _sdk_body(max_options, max_tokens=2048, model=settings.model_name)
    _assert_openrouter_body(max_body, reasoning={"max_tokens": 64}, completion_tokens=2048)
    assert max_cap == 64


def test_parallel_client_fields_cannot_reintroduce_the_other_control():
    poisoned = {
        "base_url": "https://openrouter.ai/api/v1",
        "reasoning_effort": "high",
        "extra_body": {"reasoning": {"effort": "low", "max_tokens": 256}},
        "model_kwargs": {
            "response_format": {"type": "json_object"},
            "reasoning_effort": "medium",
            "reasoning": {"effort": "high", "max_tokens": 40},
            "extra_body": {"reasoning": {"effort": "minimal", "max_tokens": 80}},
        },
    }
    effort = sanitize_chat_request("openrouter", poisoned, reasoning_mode="effort")
    effort_body = _sdk_body(effort, max_tokens=2048, model="openrouter/free")
    _assert_openrouter_body(effort_body, reasoning={"effort": "low"}, completion_tokens=2048)
    assert effort["model_kwargs"] == {"response_format": {"type": "json_object"}}
    assert "reasoning_effort" not in effort

    capped = sanitize_chat_request("openrouter", poisoned, reasoning_mode="max_tokens")
    capped_body = _sdk_body(capped, max_tokens=2048, model="openrouter/free")
    _assert_openrouter_body(capped_body, reasoning={"max_tokens": 256}, completion_tokens=2048)

    conflict = {"max_tokens": 2048, "reasoning": {"effort": "low", "max_tokens": 256}, "reasoning_effort": "low"}
    with pytest.raises(RuntimeError):
        assert_exclusive_reasoning("openrouter", conflict)


def test_openrouter_omits_json_mode_without_evidence():
    settings = _settings()
    options, _cap = _options(settings, output_tokens=2048, system=CODER_MANIFEST_SYSTEM)
    assert "response_format" not in options.get("model_kwargs", {})
    body = _sdk_body(options, max_tokens=2048, model=settings.model_name)
    assert "response_format" not in body


def test_openrouter_json_mode_is_sent_only_for_a_listed_model():
    settings = _settings(openrouter_json_object_models="openrouter/free")
    options, _cap = _options(settings, output_tokens=2048, system=CODER_MANIFEST_SYSTEM)
    assert options["model_kwargs"] == {"response_format": {"type": "json_object"}}


def test_planner_coder_and_reviewer_budgets_stay_independent(monkeypatch):
    settings = _settings(openrouter_json_object_models="openrouter/free")
    monkeypatch.setattr("app.agents.llm.get_settings", lambda: settings)
    captured = _install_recorder(monkeypatch, '{"status":"PASS","code_quality":"ok","issues":[],"recommendations":[],"follows_plan":true}')
    provider = OpenRouterLLMProvider()
    calls = [
        (PLANNER_SYSTEM, 2048),
        (CODER_MANIFEST_SYSTEM, 2048),
        (CODER_FILE_SYSTEM, 4096),
        (REVIEWER_SYSTEM, None),
    ]
    for system, budget in calls:
        if budget is None:
            provider.complete(system, "{}")
        else:
            provider.complete(system, "{}", max_output_tokens=budget)

    assert [item["max_tokens"] for item in captured] == [2048, 2048, 4096, 4096]
    for item in captured:
        assert item["extra_body"] == {"reasoning": {"effort": "low"}}
        assert "reasoning_effort" not in item
        body = _sdk_body(
            {key: value for key, value in item.items() if key not in {"api_key", "model", "temperature", "max_tokens", "max_retries"}},
            max_tokens=item["max_tokens"],
            model=item["model"],
        )
        _assert_openrouter_body(body, reasoning={"effort": "low"}, completion_tokens=item["max_tokens"])
        assert body["response_format"] == {"type": "json_object"}


def test_openai_keeps_its_effort_parameter_and_not_the_openrouter_object(monkeypatch):
    settings = _settings(model_name="gpt-4o-mini")
    options, cap = _options(
        settings,
        output_tokens=2048,
        provider="openai",
        request_extra_body={
            "reasoning_effort": "low",
            "reasoning": {"effort": "high", "max_tokens": 256},
        },
    )
    assert cap is None
    assert options["reasoning_effort"] == "low"
    assert "reasoning" not in options.get("extra_body", {})
    body = _sdk_body(options, max_tokens=2048, model="gpt-4o-mini")
    assert body["max_completion_tokens"] == 2048
    assert body["reasoning_effort"] == "low"
    assert "reasoning" not in body
    assert body["response_format"] == {"type": "json_object"}

    plain, _ = _options(settings, output_tokens=4096, provider="openai", system=CODER_FILE_SYSTEM)
    plain_body = _sdk_body(plain, max_tokens=4096, model="gpt-4o-mini")
    assert plain_body["max_completion_tokens"] == 4096
    assert "reasoning" not in plain_body
    assert "reasoning_effort" not in plain_body

    monkeypatch.setattr("app.agents.llm.get_settings", lambda: settings)
    captured = _install_recorder(monkeypatch, '{"status":"PASS"}')
    OpenAILLMProvider().complete(
        CODER_FILE_SYSTEM,
        "{}",
        max_output_tokens=4096,
        request_extra_body={"reasoning": {"effort": "low", "max_tokens": 256}},
    )
    assert captured[0]["max_tokens"] == 4096
    assert "reasoning" not in captured[0].get("extra_body", {})
    assert "reasoning_effort" not in captured[0]


def test_gemini_keeps_its_output_budget_without_openrouter_controls(monkeypatch):
    captured: dict = {}

    class _Config:
        def __init__(self, **kwargs) -> None:
            captured["config"] = kwargs

    class _Models:
        def generate_content(self, **kwargs):
            captured["request"] = kwargs
            return SimpleNamespace(
                text='{"status":"PASS"}',
                candidates=[SimpleNamespace(finish_reason="STOP")],
                usage_metadata=None,
            )

    class _Client:
        def __init__(self, api_key: str) -> None:
            captured["api_key"] = api_key
            self.models = _Models()

    import google.genai as genai
    import google.genai.types as genai_types

    monkeypatch.setattr(genai, "Client", _Client)
    monkeypatch.setattr(genai_types, "GenerateContentConfig", _Config)
    monkeypatch.setattr(
        "app.agents.llm.get_settings",
        lambda: _settings(model_name="gemini-2.5-flash", gemini_api_key="gemini-test"),
    )
    from app.agents.llm import GeminiLLMProvider

    text, usage = GeminiLLMProvider().complete("Return JSON.", "Build a task API", max_output_tokens=2048)
    assert text == '{"status":"PASS"}'
    assert usage["max_output_tokens"] == 2048
    assert captured["config"]["max_output_tokens"] == 2048
    assert captured["request"]["model"] == "gemini-2.5-flash"
    assert "reasoning" not in captured["config"]
    assert "reasoning_effort" not in captured["config"]
    serialized = json.dumps(captured["config"])
    assert "reasoning.max_tokens" not in serialized
    assert "reasoning.effort" not in serialized


def test_planner_parses_a_valid_response_from_the_exclusive_request(monkeypatch):
    settings = _settings()
    monkeypatch.setattr("app.agents.llm.get_settings", lambda: settings)
    captured = _install_recorder(monkeypatch, json.dumps(VALID_PLAN))
    monkeypatch.setattr("app.agents.planner.get_llm", lambda: OpenRouterLLMProvider())
    plan = PlannerAgent().run(
        {
            "user_request": "Build a task API with tests",
            "project_id": "openrouter-reasoning",
            "session_id": "reasoning-session",
            "requirements": "CRUD tasks",
            "planner_max_output_tokens": 2048,
            "planner_max_retries": 0,
        }
    )
    assert plan["project_goal"] == "Build a small task API."
    assert plan["files"] == ["src/api.py", "tests/test_main.py"]
    assert plan.get("parse_error") is None
    assert len(captured) == 1
    assert captured[0]["max_tokens"] == 2048
    assert captured[0]["extra_body"]["reasoning"] == {"effort": "minimal"}
    assert "max_tokens" not in captured[0]["extra_body"]["reasoning"]
    body = _sdk_body(
        {
            "base_url": captured[0]["base_url"],
            "model_kwargs": captured[0].get("model_kwargs") or {},
            "extra_body": captured[0]["extra_body"],
        },
        max_tokens=captured[0]["max_tokens"],
        model=captured[0]["model"],
    )
    _assert_openrouter_body(body, reasoning={"effort": "minimal"}, completion_tokens=2048)


def test_resolver_prefers_one_control_when_both_sources_set_both_fields():
    effort = resolve_openrouter_reasoning(
        mode="effort",
        effort="low",
        max_tokens=256,
        global_reasoning_effort="high",
        global_extra_body={"reasoning": {"max_tokens": 100, "effort": "medium"}},
        request_extra_body={"reasoning": {"effort": "low", "max_tokens": 512}},
    )
    assert effort == {"effort": "low"}
    capped = resolve_openrouter_reasoning(
        mode="effort",
        effort="low",
        max_tokens=256,
        global_reasoning_effort="high",
        request_extra_body={"reasoning_mode": "max_tokens", "reasoning": {"effort": "low", "max_tokens": 64}},
    )
    assert capped == {"max_tokens": 64}
    assert "effort" not in capped
