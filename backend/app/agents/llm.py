from __future__ import annotations

import json
import logging
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)


PLANNER_SYSTEM = """You are the Planner Agent in a software development system.
Return ONLY one valid JSON object. Do not use markdown or explanations.

Required keys:
project_goal (string), requirements (list of strings),
frontend (object with pages, components, ui_approach),
backend (object with framework, services, database),
database (object with type, models),
apis (list of objects with method, path, description),
files (list of relative paths),
tasks (list of objects with id, title, description, owner),
testing (list of strings), evaluation (list of strings),
expected_output (string), assumptions (list of strings),
dependencies (list of strings), risks (list of strings),
technical_notes (list of strings),
creation_tasks (list of objects with type and prompt).

Rules:
- Plan only the user's actual request.
- Do not write implementation code.
- Use at most 4 requirements, 5 files, 4 tasks, and 4 APIs.
- Use at most 2 items in each remaining list.
- Keep strings concise, preferably under 100 characters.
- Owners must be planner, coder, tester, or reviewer.
- Use empty lists when a field has no items.
- Do not duplicate information across fields.
- Return complete, valid JSON and nothing else."""

CODER_SYSTEM = """You are the Coder Agent. Implement the user's request according to the approved plan.

Return ONLY valid JSON in this format:
{"files":[{"path":"relative/path","content":"complete file contents"}],"notes":[]}

Rules:
- Follow the approved plan and requested technologies.
- Generate a small, complete, runnable implementation.
- Include only essential files; maximum 5 files.
- Include application code, required dependencies, and focused tests.
- Use concise code and avoid unnecessary comments or features.
- Use relative file paths only; never use absolute paths or '..'.
- Return complete file contents, not snippets or placeholders.
- Escape newlines and special characters correctly inside JSON strings.
- Do not include markdown fences or explanations outside the JSON.
- Ensure the response fits within the output-token limit."""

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

    def _connection(self, settings):
        return settings.openai_api_key, None

    def complete(self, system: str, user: str) -> tuple[str, dict[str, Any]]:
        from langchain_openai import ChatOpenAI
        from langchain_core.messages import HumanMessage, SystemMessage

        settings = get_settings()
        api_key, base_url = self._connection(settings)

        client_options = {}
        if base_url:
            client_options["base_url"] = base_url

        # Agent stages require JSON payloads. Ask OpenRouter for JSON mode so
        # its free-model router can select a compatible model and the response
        # can be parsed by the workflow.
        if self.name == "openrouter" and "json" in system.lower():
            client_options["model_kwargs"] = {
                "response_format": {"type": "json_object"},
                # OpenRouter supports this for reasoning models; it limits
                # internal reasoning so more of the completion budget remains
                # for the required JSON file payload.
                "reasoning_effort": "low",
            }

        if "coder agent" in system.lower():
            max_tokens = 8192
        elif "planner agent" in system.lower():
            max_tokens = 4096
        else:
            max_tokens = 4096
        llm = ChatOpenAI(
            api_key=api_key,
            model=settings.model_name,
            temperature=0.2,
            max_tokens=max_tokens,
            **client_options,
        )
        msg = llm.invoke(
            [SystemMessage(content=system), HumanMessage(content=user)]
        )

        content = str(msg.content)
        usage: dict[str, Any] = {"source": self.name}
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
        usage["response_length"] = len(content)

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

class GeminiLLMProvider(LLMProvider):
    """Google Gemini provider using the Google Gen AI SDK."""

    @property
    def name(self) -> str:
        return "gemini"

    def complete(self, system: str, user: str) -> tuple[str, dict[str, Any]]:
        from google import genai
        from google.genai import types

        settings = get_settings()

        if not settings.gemini_api_key.strip():
            raise RuntimeError(
                "GEMINI_API_KEY is missing from the root .env file."
            )

        client = genai.Client(
            api_key=settings.gemini_api_key.strip()
        )

        response = client.models.generate_content(
            model=settings.model_name,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                temperature=0.2,
                max_output_tokens=4096,
                response_mime_type="application/json",
            ),
        )

        result = response.text

        if not result:
            raise RuntimeError(
                "Gemini returned an empty response. "
                "Check the model, API access, and response feedback."
            )

        usage: dict[str, Any] = {
            "source": "gemini",
            "prompt_tokens": None,
            "completion_tokens": None,
        }

        metadata = getattr(response, "usage_metadata", None)

        if metadata is not None:
            usage["prompt_tokens"] = getattr(
                metadata, "prompt_token_count", None
            )
            usage["completion_tokens"] = getattr(
                metadata, "candidates_token_count", None
            )

        return result, usage

class UnconfiguredLLMProvider(LLMProvider):
    @property
    def name(self) -> str:
        return "unconfigured"

    def complete(self, system: str, user: str) -> tuple[str, dict[str, Any]]:
        raise RuntimeError(
            "OPENAI_API_KEY is not configured. Live planning and coding require a server-side API key. "
            "Set OPENAI_API_KEY and keep DEMO_MODE=false. Internal tests may enable DEMO_MODE explicitly."
        )


def get_llm() -> LLMProvider:
    settings = get_settings()

    if settings.demo_mode:
        return DemoLLMProvider()

    provider = settings.llm_provider.strip().lower()

    if provider == "gemini" and settings.gemini_api_key.strip():
        return GeminiLLMProvider()

    if provider == "openrouter" and settings.openrouter_api_key.strip():
        return OpenRouterLLMProvider()

    if provider == "openai" and settings.openai_api_key.strip():
        return OpenAILLMProvider()

    return UnconfiguredLLMProvider()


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


def _planner_user_request(user: str) -> str:
    text = (user or "").strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            req = str(data.get("user_request") or data.get("requirements") or "").strip()
            if req:
                return req
    except json.JSONDecodeError:
        pass
    return text


def demo_plan(user: str) -> dict[str, Any]:
    request = _planner_user_request(user)
    lowered = request.lower()
    student = any(k in lowered for k in ("student", "crud", "rest api", "management api"))
    extra_notes: list[str] = []
    if "jwt" in lowered or "auth" in lowered:
        extra_notes.append("Include authentication constraints from the current request.")
    if "role" in lowered:
        extra_notes.append("Extend access control with role-based rules from prior context if memory is present.")
    goal = (
        "Create a REST API for managing student records."
        if student
        else (request.split(".")[0][:240] or "Implement the requested software with tests.")
    )
    apis = [
        {"method": "GET", "path": "/students", "description": "List all students"},
        {"method": "POST", "path": "/students", "description": "Create a student"},
        {"method": "GET", "path": "/students/{id}", "description": "Get one student"},
        {"method": "PUT", "path": "/students/{id}", "description": "Update a student"},
        {"method": "DELETE", "path": "/students/{id}", "description": "Delete a student"},
        {"method": "GET", "path": "/health", "description": "Process health check"},
    ]
    files = [
        "src/__init__.py",
        "src/records.py",
        "src/api.py",
        "tests/test_records.py",
        "tests/test_api.py",
        "requirements.txt",
        "pytest.ini",
        "README.md",
    ]
    return {
        "project_goal": goal,
        "requirements": [
            "CRUD operations for student records",
            "Input validation with structured errors",
            "Automated pytest coverage of happy path and not-found cases",
            "Runnable FastAPI application with a health endpoint",
            "README documenting tests and how to start the API",
        ],
        "frontend": {
            "pages": [],
            "components": [],
            "ui_approach": "No product UI. Preview uses the platform API Explorer against the live FastAPI process.",
        },
        "backend": {
            "framework": "FastAPI",
            "services": ["StudentStore", "Pydantic request models"],
            "database": "In-process store suitable for SQLite-compatible records",
        },
        "database": {
            "type": "In-memory StudentStore (SQLite-compatible domain model)",
            "models": ["Student(student_id, name, email)"],
        },
        "apis": apis,
        "files": files,
        "tasks": [
            {"id": "T1", "title": "Define domain models", "description": "Student dataclass and store", "owner": "coder"},
            {"id": "T2", "title": "Implement REST endpoints", "description": "CRUD + health on FastAPI", "owner": "coder"},
            {"id": "T3", "title": "Write tests", "description": "pytest for domain and API", "owner": "coder"},
            {"id": "T4", "title": "Document", "description": "README with run and test commands", "owner": "coder"},
        ],
        "testing": [
            "CRUD operations",
            "Validation errors",
            "Not-found cases",
            "Health endpoint",
        ],
        "evaluation": [
            "All requested endpoints exist",
            "pytest must execute and pass",
            "Generated project must start",
            "Health check must succeed",
        ],
        "expected_output": "A running FastAPI Student Management API with tests, README, and live preview.",
        "assumptions": [
            "Demo Mode may simulate planner/coder LLM text, but files, tests, and the process are real.",
            "No Docker isolation unless Docker is actually available.",
        ],
        "dependencies": ["T2 depends on T1", "T3 depends on T2", "uvicorn + fastapi + pytest must be present in the sandbox"],
        "risks": [
            "Preview fails if the process cannot bind a port",
            "Missing packages cannot be pip-installed on the host",
        ],
        "technical_notes": [
            "DEMO / SIMULATED planner text. Generated files and pytest are real.",
            *extra_notes,
        ],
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



