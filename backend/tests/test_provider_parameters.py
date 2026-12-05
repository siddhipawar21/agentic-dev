"""Regression tests for provider parameter rejection handling and syntax validation."""

import pytest
from unittest.mock import MagicMock, patch
from app.agents.llm import (
    classify_llm_exception,
    LLMCallError,
    OpenAILLMProvider,
    RoutedLLMProvider,
    GeminiLLMProvider,
    bind_provider_attempt_scope,
    reset_provider_attempt_scope,
)
from app.agents.coder import CoderAgent
from app.config import Settings


def test_classify_parameter_rejection():
    """Verify that HTTP 400 parameter rejections are classified as invalid_request."""
    class FakeHttp400(Exception):
        def __init__(self):
            super().__init__("The provider rejected request: unsupported parameter response_format")
            self.status_code = 400

    exc = FakeHttp400()
    classified = classify_llm_exception(exc)
    assert classified is not None
    assert classified.kind == "invalid_request"
    assert "not a quota error" in str(classified)


def test_openai_provider_retries_without_unsupported_kwargs():
    """When a provider rejects model_kwargs with 400 invalid_request, retry without model_kwargs."""
    provider = OpenAILLMProvider()

    first_call = True

    def fake_invoke(messages):
        nonlocal first_call
        if first_call:
            first_call = False
            class BadRequestError(Exception):
                def __init__(self):
                    super().__init__("unsupported parameter: response_format")
                    self.status_code = 400
            raise BadRequestError()
        mock_msg = MagicMock()
        mock_msg.content = '{"result": "success"}'
        mock_msg.usage_metadata = {"input_tokens": 10, "output_tokens": 10}
        mock_msg.response_metadata = {}
        return mock_msg

    with patch("langchain_openai.ChatOpenAI") as MockChat:
        mock_instance = MagicMock()
        mock_instance.invoke.side_effect = fake_invoke
        MockChat.return_value = mock_instance

        # Test complete with json in system
        content, usage = provider.complete(
            system="Generate a json object",
            user="test prompt",
        )
        assert '{"result": "success"}' in content
        # Ensure ChatOpenAI was called twice: once with model_kwargs and once without
        assert MockChat.call_count == 2
        # Second call should not have model_kwargs
        second_call_kwargs = MockChat.call_args_list[1][1]
        assert "model_kwargs" not in second_call_kwargs


def test_routed_llm_falls_back_on_invalid_request(monkeypatch):
    """RoutedLLMProvider triggers fallback when primary fails with invalid_request."""
    cfg = Settings(
        llm_provider="openai",
        model_name="test-model",
        llm_allow_provider_fallback=True,
        fallback_llm_provider="gemini",
        fallback_model_name="gemini-3-flash-preview",
        openai_api_key="sk-test",
        gemini_api_key="gem-test",
    )

    def fake_openai_complete(self, system, user, max_output_tokens=None, *, request_extra_body=None, model_name=None):
        raise LLMCallError(
            "invalid_request",
            "The provider rejected the request parameters. This is not a quota error."
        )

    def fake_gemini_complete(self, system, user, max_output_tokens=None, *, request_extra_body=None, model_name=None):
        return "fallback code", {"source": "gemini", "tokens": 42}

    monkeypatch.setattr(OpenAILLMProvider, "complete", fake_openai_complete)
    monkeypatch.setattr(GeminiLLMProvider, "complete", fake_gemini_complete)

    token = bind_provider_attempt_scope()
    try:
        routed = RoutedLLMProvider(stage="coder", settings=cfg)
        content, usage = routed.complete(system="test sys", user="test user")
        assert content == "fallback code"
        assert usage.get("fallback_used") is True
        assert usage.get("fallback_provider") == "gemini"
    finally:
        reset_provider_attempt_scope(token)


def test_coder_coordinator_syntax_error_marked_failed(monkeypatch):
    """Verify that files with syntax errors are marked failed and not completed in CoderAgent."""
    class FakeLLM:
        name = "fake"
        def complete(self, system, user, max_output_tokens=None, request_extra_body=None):
            import json
            sys_lower = system.lower()
            if "manifest" in sys_lower and "return one complete json object for the single requested file" not in sys_lower:
                return json.dumps({
                    "files": [
                        {"path": "backend/broken.py", "purpose": "broken python file", "depends_on": [], "syntax_validation": True, "required": True}
                    ]
                }), {"source": "mock"}
            # Return valid JSON containing broken Python syntax with matching path
            return json.dumps({"path": "backend/broken.py", "content": "def broken():\n    print('missing paren'\n"}), {"source": "mock"}

    monkeypatch.setattr("app.agents.coder.get_llm", lambda: FakeLLM())
    agent = CoderAgent()
    result = agent.run({
        "project_id": "test-syntax-fail",
        "session_id": "s-syntax",
        "user_request": "Build app",
        "plan": {"project_objective": "Test syntax check"},
        "coder_max_workers": 1,
    })

    assert result["generation_status"] == "failed"
    summary = result.get("worker_summary") or {}
    tasks = summary.get("tasks") or []
    broken_task = next((t for t in tasks if t["path"] == "backend/broken.py"), None)
    assert broken_task is not None
    assert broken_task["status"] == "failed"
    assert broken_task["ui_state"] == "Failed"
    assert broken_task["validation_status"] == "syntax_error"
