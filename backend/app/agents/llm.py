from __future__ import annotations

import json
import logging
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)


PLANNER_SYSTEM = """You are the Planner Agent in a multi-agent software development system.
Analyze the user request and return ONLY valid JSON with keys:
project_goal, requirements (list), tasks (list of {id, title, description, owner}),
dependencies (list), technical_notes (list), expected_output (string),
creation_tasks (list of {type, prompt} for optional image/audio/video/document/presentation tools; empty if not needed).
Owners must be planner, coder, tester, or reviewer. Do not write implementation code.
If the user asks for a website plus a hero image, include a software task and an image creation_task."""

CODER_SYSTEM = """You are the Coder Agent. You must produce a complete, runnable project as files.
Return ONLY valid JSON:
{"files": [{"path": "relative/path.py", "content": "full file contents"}], "notes": []}

Rules:
- Create a small Python FastAPI service under src/ plus tests/ and README.md.
- Include src/records.py domain logic and src/api.py FastAPI CRUD app named `app`.
- Every path is relative to the project workspace. No absolute paths, no '..'.
- Include pytest tests that can run with: python -m pytest tests -q
- Include pytest.ini with pythonpath = . and a requirements.txt listing pytest and fastapi.
- Put real implementation in file contents. Do not describe code in notes instead of files.
- Prefer stdlib plus pytest and FastAPI. Do not require network access.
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
            "Target a FastAPI service plus pytest so the app can be previewed locally",
        ],
        "expected_output": "A Python FastAPI package with src/, tests/, README.md, and requirements.txt",
        "creation_tasks": [],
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
                "path": "src/api.py",
                "content": DEMO_API_PY,
            },
            {
                "path": "tests/test_records.py",
                "content": DEMO_TESTS_PY,
            },
            {
                "path": "tests/test_api.py",
                "content": DEMO_API_TESTS_PY,
            },
            {
                "path": "requirements.txt",
                "content": "pytest>=8.0.0\nfastapi>=0.115.0\nuvicorn>=0.34.0\nhttpx>=0.28.0\n",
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
                    "## Run tests\n\n```bash\npython -m pytest tests -q\n```\n\n"
                    "## Run the API\n\n```bash\npython -m uvicorn src.api:app --host 127.0.0.1 --port 8000\n```\n"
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

    def update(self, student_id: str, name: str | None = None, email: str | None = None) -> Student:
        student = self.get(student_id)
        if name is not None:
            if not name.strip():
                raise ValueError("name is required")
            student.name = name
        if email is not None:
            if "@" not in email:
                raise ValueError("email must contain @")
            student.email = email
        return student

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

DEMO_API_PY = '''from __future__ import annotations

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from src.records import Student, StudentStore

app = FastAPI(title="Student Management API", version="1.0.0")
STORE = StudentStore()


class StudentIn(BaseModel):
    student_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    email: str = Field(min_length=3)


class StudentPatch(BaseModel):
    name: str | None = None
    email: str | None = None


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/")
def root() -> dict:
    return {"name": "Student Management API", "docs": "/docs", "students": "/students"}


@app.get("/students")
def list_students() -> list[dict]:
    return STORE.list()


@app.post("/students", status_code=201)
def create_student(body: StudentIn) -> dict:
    try:
        student = STORE.add(Student(body.student_id, body.name, body.email))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"student_id": student.student_id, "name": student.name, "email": student.email}


@app.get("/students/{student_id}")
def get_student(student_id: str) -> dict:
    try:
        student = STORE.get(student_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="student not found") from exc
    return {"student_id": student.student_id, "name": student.name, "email": student.email}


@app.put("/students/{student_id}")
def update_student(student_id: str, body: StudentPatch) -> dict:
    try:
        student = STORE.update(student_id, name=body.name, email=body.email)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="student not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"student_id": student.student_id, "name": student.name, "email": student.email}


@app.delete("/students/{student_id}", status_code=204)
def delete_student(student_id: str) -> Response:
    try:
        STORE.delete(student_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="student not found") from exc
    return Response(status_code=204)
'''

DEMO_API_TESTS_PY = '''from fastapi.testclient import TestClient
from src.api import app, STORE
from src.records import Student


client = TestClient(app)


def setup_function():
    STORE._items.clear()


def test_health():
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_create_and_list_students():
    res = client.post("/students", json={"student_id": "s1", "name": "Ada Lovelace", "email": "ada@example.com"})
    assert res.status_code == 201
    listed = client.get("/students")
    assert listed.status_code == 200
    assert any(item["student_id"] == "s1" for item in listed.json())


def test_get_update_delete():
    STORE.add(Student("s9", "Grace", "grace@example.com"))
    got = client.get("/students/s9")
    assert got.status_code == 200
    upd = client.put("/students/s9", json={"name": "Grace Hopper"})
    assert upd.status_code == 200
    assert upd.json()["name"] == "Grace Hopper"
    deleted = client.delete("/students/s9")
    assert deleted.status_code == 204
    missing = client.get("/students/s9")
    assert missing.status_code == 404
'''

