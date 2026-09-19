from __future__ import annotations

import json
import logging
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)


PLANNER_SYSTEM = """You are the Planner Agent in a multi-agent software development system.
Analyze the user request and return ONLY valid JSON with keys:
project_goal, requirements (list), tasks (list of {id, title, description, owner}),
dependencies (list), technical_notes (list), expected_output (string).
Do not write implementation code."""

CODER_SYSTEM = """You are the Coder Agent. You must produce a complete, runnable project as files.
Return ONLY valid JSON:
{"files": [{"path": "relative/path.py", "content": "full file contents"}], "notes": []}

Rules:
- Create a small Python package under src/ plus tests/ and README.md.
- Every path is relative to the project workspace. No absolute paths, no '..'.
- Include pytest tests that can run with: python -m pytest tests -q
- Include pytest.ini with pythonpath = . and a requirements.txt listing pytest.
- Put real implementation in file contents. Do not describe code in notes instead of files.
- Prefer stdlib plus pytest. Do not require network access.
- If feedback describes failing tests, fix those files."""

TESTER_SYSTEM = """You are the Tester Agent. Summarize executed test results.
Do not invent passing tests. Use only the provided execution log.
Return JSON: status, tests_run, tests_passed, tests_failed, errors, recommendations, log_excerpt."""

REVIEWER_SYSTEM = """You are the Reviewer Agent. Review the actual generated files and executed test results.
Return JSON: status (PASS or FAIL), code_quality, issues (list), recommendations (list), follows_plan (bool).
If files_on_disk is empty, status must be FAIL.
If tests were not executed and passed, status must be FAIL.
Do not invent files, tests, or scores."""


class LLMProvider:
    def complete(self, system: str, user: str) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError

    @property
    def name(self) -> str:
        return "base"


class DemoLLMProvider(LLMProvider):
    """Deterministic DEMO MODE provider. Outputs are labeled simulated."""

    @property
    def name(self) -> str:
        return "demo"

    def complete(self, system: str, user: str) -> tuple[str, dict[str, Any]]:
        usage = {"prompt_tokens": None, "completion_tokens": None, "source": "DEMO / SIMULATED"}
        if "Planner Agent" in system:
            return json.dumps(demo_plan(user)), usage
        if "Coder Agent" in system:
            return json.dumps(demo_coder_files(user)), usage
        if "Tester Agent" in system:
            return json.dumps(
                {
                    "status": "PENDING",
                    "note": "Tester must use executed results, not this stub.",
                    "demo": True,
                }
            ), usage
        if "Reviewer Agent" in system:
            return json.dumps(demo_review()), usage
        return json.dumps({"message": "DEMO / SIMULATED response", "echo": user[:400]}), usage


class OpenAILLMProvider(LLMProvider):
    @property
    def name(self) -> str:
        return "openai"

    def complete(self, system: str, user: str) -> tuple[str, dict[str, Any]]:
        from langchain_openai import ChatOpenAI
        from langchain_core.messages import HumanMessage, SystemMessage

        settings = get_settings()
        llm = ChatOpenAI(
            api_key=settings.openai_api_key,
            model=settings.model_name,
            temperature=0.2,
            max_tokens=4096,
        )
        msg = llm.invoke([SystemMessage(content=system), HumanMessage(content=user)])
        usage: dict[str, Any] = {"source": "openai"}
        meta = getattr(msg, "usage_metadata", None) or {}
        if meta:
            usage["prompt_tokens"] = meta.get("input_tokens")
            usage["completion_tokens"] = meta.get("output_tokens")
        else:
            usage["prompt_tokens"] = None
            usage["completion_tokens"] = None
        return str(msg.content), usage


def get_llm() -> LLMProvider:
    settings = get_settings()
    if settings.effective_demo_mode:
        return DemoLLMProvider()
    if settings.openai_api_key.strip():
        return OpenAILLMProvider()
    return DemoLLMProvider()


def parse_json_payload(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
    raise ValueError("Model did not return valid JSON")


def demo_plan(user: str) -> dict[str, Any]:
    snippet = user[:180].replace("\n", " ")
    return {
        "project_goal": f"Implement the requested software: {snippet}",
        "requirements": [
            "Expose a small REST-style Python module for the described domain",
            "Validate inputs and return structured errors",
            "Include automated tests under tests/",
            "Document usage in README.md",
        ],
        "tasks": [
            {"id": "T1", "title": "Define domain models", "description": "Create core data structures", "owner": "coder"},
            {"id": "T2", "title": "Implement operations", "description": "CRUD or requested behavior", "owner": "coder"},
            {"id": "T3", "title": "Write tests", "description": "pytest coverage of happy path and errors", "owner": "coder"},
            {"id": "T4", "title": "Document", "description": "README with run instructions", "owner": "coder"},
        ],
        "dependencies": ["T2 depends on T1", "T3 depends on T2"],
        "technical_notes": [
            "DEMO / SIMULATED plan generated without an LLM provider",
            "Target a stdlib-only Python package so tests can run locally",
        ],
        "expected_output": "A Python package with src/, tests/, README.md, and requirements.txt",
        "demo_simulated": True,
    }


def demo_coder_files(user: str) -> dict[str, Any]:
    return {
        "files": [
            {
                "path": "src/__init__.py",
                "content": '"""Generated student-records style module (DEMO / SIMULATED generation)."""\n\nfrom .records import StudentStore, Student\n\n__all__ = ["StudentStore", "Student"]\n',
            },
            {
                "path": "src/records.py",
                "content": DEMO_RECORDS_PY,
            },
            {
                "path": "tests/test_records.py",
                "content": DEMO_TESTS_PY,
            },
            {
                "path": "requirements.txt",
                "content": "pytest>=8.0.0\n",
            },
            {
                "path": "pytest.ini",
                "content": "[pytest]\npythonpath = .\ntestpaths = tests\n",
            },
            {
                "path": "README.md",
                "content": (
                    "# Generated project (DEMO / SIMULATED)\n\n"
                    "This workspace was produced by the Coder Agent in DEMO MODE.\n\n"
                    f"## Request\n\n{user[:800]}\n\n"
                    "## Run tests\n\n```bash\npython -m pytest tests -q\n```\n"
                ),
            },
        ],
        "notes": ["DEMO / SIMULATED implementation. Not an experimental LLM result."],
        "demo_simulated": True,
    }


def demo_review() -> dict[str, Any]:
    return {
        "status": "PASS",
        "code_quality": "DEMO / SIMULATED review: structure matches the plan (src, tests, README).",
        "issues": [],
        "recommendations": ["Connect a real LLM provider for non-simulated reviews."],
        "follows_plan": True,
        "demo_simulated": True,
    }


DEMO_RECORDS_PY = '''from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Dict, List


@dataclass
class Student:
    student_id: str
    name: str
    email: str

    def __post_init__(self) -> None:
        if not self.student_id.strip():
            raise ValueError("student_id is required")
        if not self.name.strip():
            raise ValueError("name is required")
        if "@" not in self.email:
            raise ValueError("email must contain @")


class StudentStore:
    def __init__(self) -> None:
        self._items: Dict[str, Student] = {}

    def add(self, student: Student) -> Student:
        if student.student_id in self._items:
            raise ValueError("student already exists")
        self._items[student.student_id] = student
        return student

    def get(self, student_id: str) -> Student:
        if student_id not in self._items:
            raise KeyError("student not found")
        return self._items[student_id]

    def list(self) -> List[dict]:
        return [asdict(s) for s in self._items.values()]

    def delete(self, student_id: str) -> None:
        if student_id not in self._items:
            raise KeyError("student not found")
        del self._items[student_id]
'''

DEMO_TESTS_PY = '''from src.records import Student, StudentStore
import pytest


def test_add_and_get():
    store = StudentStore()
    s = Student("s1", "Ada Lovelace", "ada@example.com")
    store.add(s)
    assert store.get("s1").name == "Ada Lovelace"


def test_duplicate_rejected():
    store = StudentStore()
    store.add(Student("s1", "Ada", "ada@example.com"))
    with pytest.raises(ValueError):
        store.add(Student("s1", "Ada", "ada@example.com"))


def test_invalid_email():
    with pytest.raises(ValueError):
        Student("s2", "Grace", "not-an-email")


def test_delete_missing():
    store = StudentStore()
    with pytest.raises(KeyError):
        store.delete("missing")
'''
