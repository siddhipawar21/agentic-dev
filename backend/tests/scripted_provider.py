"""Unit-test model double.

This is not a product mode. It never runs in the application. Tests use it so
the suite can exercise workflow code without a live provider call.
"""

from __future__ import annotations

import json
from typing import Any


def _request_text(user: str) -> str:
    text = user or ""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return text
    if isinstance(data, dict):
        for key in ("user_request", "requirements", "original_request"):
            value = str(data.get(key) or "").strip()
            if value:
                return value
    return text


def _student(text: str) -> bool:
    return "student" in text.lower()


_STUDENT_API = '''from __future__ import annotations

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

app = FastAPI()
STORE: dict[str, dict] = {}


class StudentIn(BaseModel):
    student_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    email: str


class StudentPatch(BaseModel):
    name: str | None = None
    email: str | None = None


def _check_email(email: str) -> None:
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="invalid email")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/students")
def list_students() -> list:
    return list(STORE.values())


@app.post("/students", status_code=201)
def create_student(body: StudentIn) -> dict:
    _check_email(body.email)
    if body.student_id in STORE:
        raise HTTPException(status_code=409, detail="exists")
    STORE[body.student_id] = body.model_dump()
    return STORE[body.student_id]


@app.get("/students/{student_id}")
def get_student(student_id: str) -> dict:
    if student_id not in STORE:
        raise HTTPException(status_code=404, detail="missing")
    return STORE[student_id]


@app.put("/students/{student_id}")
def update_student(student_id: str, body: StudentPatch) -> dict:
    current = STORE.get(student_id)
    if current is None:
        raise HTTPException(status_code=404, detail="missing")
    if body.name is not None:
        current["name"] = body.name
    if body.email is not None:
        _check_email(body.email)
        current["email"] = body.email
    STORE[student_id] = current
    return current


@app.delete("/students/{student_id}")
def delete_student(student_id: str) -> Response:
    if student_id not in STORE:
        raise HTTPException(status_code=404, detail="missing")
    del STORE[student_id]
    return Response(status_code=204)
'''

_STUDENT_TESTS = '''from fastapi.testclient import TestClient
from src.api import STORE, app

client = TestClient(app)


def setup_function():
    STORE.clear()


def test_health():
    assert client.get("/health").status_code == 200


def test_create_and_list():
    created = client.post("/students", json={"student_id": "s1", "name": "Ada", "email": "ada@example.com"})
    assert created.status_code == 201
    listed = client.get("/students")
    assert listed.status_code == 200
    assert listed.json()[0]["student_id"] == "s1"


def test_get_and_update():
    client.post("/students", json={"student_id": "s1", "name": "Ada", "email": "ada@example.com"})
    assert client.get("/students/s1").status_code == 200
    updated = client.put("/students/s1", json={"name": "Ada Lovelace"})
    assert updated.status_code == 200
    assert updated.json()["name"] == "Ada Lovelace"


def test_delete_missing():
    assert client.delete("/students/missing").status_code == 404
'''

_GENERIC_APP = '''def answer() -> int:
    return 1
'''

_GENERIC_TESTS = '''from src.app import answer


def test_answer():
    assert answer() == 1
'''


class ScriptedTestProvider:
    """Returns schema-valid JSON. It does not contact a provider."""

    name = "openrouter"

    def complete(self, system: str, user: str, max_output_tokens: int | None = None, **kwargs: Any):
        del max_output_tokens, kwargs
        usage = {"finish_reason": "stop", "source": "unit-test-double", "prompt_tokens": 1, "completion_tokens": 1}
        lowered = system.lower()
        text = _request_text(user)
        if "planner agent" in lowered:
            return json.dumps(_plan(text)), usage
        if "manifest" in lowered:
            return json.dumps(_manifest(text)), usage
        if "reviewer agent" in lowered:
            return json.dumps(
                {
                    "status": "PASS",
                    "code_quality": "Reviewed the files and test results supplied in the request.",
                    "issues": [],
                    "recommendations": [],
                    "follows_plan": True,
                }
            ), usage
        if "coder agent" in lowered or "content" in lowered:
            return json.dumps(_file(user, text)), usage
        raise AssertionError("unit-test double received an unexpected prompt")


def _plan(text: str) -> dict:
    student = _student(text)
    goal = (text.strip().split("\n")[0] or "Implement the submitted software")[:180]
    files = ["src/api.py", "tests/test_api.py", "README.md"] if student else ["src/app.py", "tests/test_app.py", "README.md"]
    apis = (
        [{"method": "GET", "path": "/students", "description": "List records"}]
        if student
        else [{"method": "GET", "path": "/transactions", "description": "List records"}]
        if "transaction" in text.lower()
        else []
    )
    return {
        "project_objective": goal,
        "requirements_summary": [text.strip()[:240] or "Submitted requirements"],
        "implementation_steps": ["Create the source file", "Add tests", "Add a README"],
        "files": files,
        "dependencies": ["fastapi", "pytest"] if student else ["pytest"],
        "test_strategy": ["Run pytest on the generated tests"],
        "acceptance_criteria": ["Pytest passes", "README exists"],
        "risks": [],
        "apis": apis,
        "backend": {"framework": "FastAPI" if student else "Python", "database": "memory"},
        "testing": ["pytest"],
        "evaluation": ["Tests must execute and pass"],
    }


def _manifest(text: str) -> dict:
    if _student(text):
        specs = [
            ("src/__init__.py", "Package marker", False),
            ("src/api.py", "HTTP API", True),
            ("tests/test_api.py", "API tests", True),
            ("README.md", "Project readme", False),
        ]
    else:
        specs = [
            ("src/__init__.py", "Package marker", False),
            ("src/app.py", "Application module", True),
            ("tests/test_app.py", "Unit tests", True),
            ("README.md", "Project readme", False),
        ]
    return {
        "files": [
            {
                "path": path,
                "purpose": purpose,
                "depends_on": [],
                "syntax_validation": path.endswith(".py"),
                "required": True,
            }
            for path, purpose, _py in specs
        ]
    }


def _file(user: str, text: str) -> dict:
    path = ""
    try:
        data = json.loads(user)
        if isinstance(data, dict):
            path = str(data.get("path") or "")
    except json.JSONDecodeError:
        path = ""
    student = _student(text) or _student(user)
    readme = f"# Project\n\n{text.strip()[:400]}\n"
    contents = {
        "src/__init__.py": '"""Generated package."""\n',
        "src/api.py": _STUDENT_API,
        "tests/test_api.py": _STUDENT_TESTS,
        "src/app.py": _GENERIC_APP,
        "tests/test_app.py": _GENERIC_TESTS,
        "README.md": readme,
    }
    if path not in contents:
        if student:
            path = "src/api.py"
        else:
            path = "src/app.py"
    return {"path": path, "content": contents[path], "complete": True}
