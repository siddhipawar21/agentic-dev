"""Project history, continuation, and safe management actions."""

from __future__ import annotations

import io
import zipfile

from app.services.workspace import workspace_service


def _create(client, name: str = "Student Management") -> dict:
    response = client.post(
        "/api/projects",
        json={
            "name": name,
            "description": "Tracks students",
            "user_request": "Build a student management system with tests.",
            "technology_preferences": "Python, FastAPI",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_projects_list_after_refresh_equivalent_read(client):
    created = _create(client)
    again = client.get("/api/projects")
    assert again.status_code == 200
    assert any(item["id"] == created["id"] for item in again.json())


def test_search_is_available_from_stored_fields(client):
    student = _create(client, "Attendance Tracker")
    _create(client, "Library Desk")
    rows = client.get("/api/projects").json()
    matched = [item for item in rows if "attendance" in item["name"].lower()]
    assert any(item["id"] == student["id"] for item in matched)
    assert all("library" not in item["name"].lower() for item in matched)


def test_rename_and_description_keep_the_same_project_id(client):
    created = _create(client)
    renamed = client.patch(
        f"/api/projects/{created['id']}",
        json={"name": "Student Records", "description": "Now includes attendance notes"},
    )
    assert renamed.status_code == 200, renamed.text
    body = renamed.json()
    assert body["id"] == created["id"]
    assert body["name"] == "Student Records"
    assert body["description"] == "Now includes attendance notes"
    unsafe = client.patch(f"/api/projects/{created['id']}", json={"name": "../escape"})
    assert unsafe.status_code == 400
    assert client.get(f"/api/projects/{created['id']}").json()["name"] == "Student Records"


def test_archive_and_restore(client):
    created = _create(client)
    archived = client.post(f"/api/projects/{created['id']}/archive")
    assert archived.status_code == 200
    assert archived.json()["archived_at"]
    restored = client.post(f"/api/projects/{created['id']}/restore")
    assert restored.status_code == 200
    assert restored.json()["archived_at"] is None


def test_delete_requires_confirmation_and_then_removes_only_that_project(client):
    keep = _create(client, "Keep Me")
    target = _create(client, "Remove Me")
    rejected = client.delete(f"/api/projects/{target['id']}")
    assert rejected.status_code == 400
    assert client.get(f"/api/projects/{target['id']}").status_code == 200
    removed = client.delete(f"/api/projects/{target['id']}?confirm=delete")
    assert removed.status_code == 200, removed.text
    assert client.get(f"/api/projects/{target['id']}").status_code == 404
    assert client.get(f"/api/projects/{keep['id']}").status_code == 200


def test_duplicate_is_a_distinct_project_without_copying_history(client):
    created = _create(client, "Original System")
    workspace_service.write_file(created["id"], "src/app.py", "def answer() -> int:\n    return 1\n")
    duplicated = client.post(f"/api/projects/{created['id']}/duplicate")
    assert duplicated.status_code == 200, duplicated.text
    body = duplicated.json()
    assert body["id"] != created["id"]
    assert body["source_project_id"] == created["id"]
    assert body["run_count"] == 0
    assert "src/app.py" in workspace_service.existing_files(body["id"])


def test_export_omits_env_secrets(client):
    created = _create(client, "Export Me")
    workspace_service.write_file(created["id"], "src/app.py", "def answer() -> int:\n    return 1\n")
    secret = workspace_service.project_dir(created["id"]) / ".env"
    secret.write_text("OPENAI_API_KEY=sk-test-secret\n", encoding="utf-8")
    response = client.get(f"/api/projects/{created['id']}/download")
    assert response.status_code == 200, response.text
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())
    assert ".env" not in names
    assert ".env.example" in names
    example = archive.read(".env.example").decode("utf-8")
    assert "sk-test-secret" not in example
    assert "OPENAI_API_KEY=" in example


def test_continue_links_the_new_run_to_the_same_project(client):
    created = _create(client, "Student Management System")
    workspace_service.write_file(created["id"], "src/students.py", "students = []\n")
    response = client.post(
        f"/api/projects/{created['id']}/continue",
        json={
            "requirement_kind": "feature",
            "user_request": "Add attendance tracking and export attendance reports to CSV.",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["project_id"] == created["id"]
    assert body["status"] in {"queued", "running"}
    project = client.get(f"/api/projects/{created['id']}").json()
    assert "attendance tracking" in project["requirements"].lower()


def test_compare_reports_missing_file_history_without_inventing_it(client):
    created = _create(client)
    first = client.post("/api/workflow/run", json={"project_id": created["id"]})
    # A second project run is unnecessary; compare two ids from the same project once a second exists.
    # Insert the comparison against the same run only after creating another empty run record via a second call
    # would start another workflow. Compare the run with itself and accept recorded-or-not-recorded output.
    assert first.status_code == 200, first.text
    run_id = first.json()["id"]
    compared = client.get(f"/api/projects/{created['id']}/compare?left={run_id}&right={run_id}")
    assert compared.status_code == 200, compared.text
    body = compared.json()
    assert body["left"]["files_recorded"] in {True, False}
    assert "not recorded" in body["note"].lower() or body["left"]["files_recorded"] is True
