import os
import sys
import time
import json
from pathlib import Path
import httpx

# Ensure real environment from .env is loaded
backend_dir = Path(__file__).resolve().parent / "backend"
sys.path.insert(0, str(backend_dir))

from dotenv import load_dotenv
load_dotenv(Path(".env"), override=True)

from app.auth.session import issue_token, CurrentUser, COOKIE_NAME

session_token = issue_token(CurrentUser(id="dev-user-1", email="dev@aegisforge.io", name="Lead Engineer"))
cookies = {COOKIE_NAME: session_token}

client = httpx.Client(base_url="http://127.0.0.1:8000", cookies=cookies, timeout=60.0)

health = client.get("/health").json()
print(f"[Health] Provider: {health.get('llm_provider')}, Model: {health.get('llm_model')}")

print("\n--- Step 3: Creating Fresh Autonomous Project ---")
project_payload = {
    "name": "TaskPulse AI - Project Platform",
    "user_request": (
        "Build a fullstack task tracking platform called TaskPulse AI with a FastAPI backend, "
        "SQLite database, task CRUD endpoints (create, list, update, delete), an interactive HTML dashboard UI "
        "displaying metrics and task list with real-time UI, and automated tests."
    ),
    "max_iterations": 3,
}

proj_res = client.post("/api/projects", json=project_payload)
print(f"Project creation HTTP status: {proj_res.status_code}")
if proj_res.status_code != 200:
    print("Project creation failed:", proj_res.text)
    sys.exit(1)

project_data = proj_res.json()
project_id = project_data["id"]
print(f"Project created: ID={project_id}, Name={project_data.get('name')}")

print("\n--- Starting Autonomous Workflow Run ---")
run_payload = {
    "project_id": project_id,
    "user_request": project_payload["user_request"],
    "max_iterations": 3,
}

run_res = client.post("/api/workflow/run", json=run_payload)
print(f"Workflow run start HTTP status: {run_res.status_code}")
if run_res.status_code != 200:
    print("Run start failed:", run_res.text)
    sys.exit(1)

run_data = run_res.json()
run_id = run_data["id"]
print(f"Workflow Run ID: {run_id}")

print("\n--- Monitoring Autonomous Execution ---")
seen_events = set()
deadline = time.time() + 900  # 15 minute timeout

approved = False
final_status = "unknown"

while time.time() < deadline:
    st_res = client.get(f"/api/workflow/{run_id}/status")
    if st_res.status_code == 200:
        st_data = st_res.json()
        current_status = st_data.get("status")
        current_phase = st_data.get("phase")

        # Auto-approve plan when planner finishes
        if current_status == "awaiting_plan_approval" and not approved:
            print(f"\n[Plan Approval] Plan generated. Phase: {current_phase}. Approving plan...")
            appr_res = client.post(f"/api/workflow/{run_id}/plan/approve")
            print(f"[Plan Approval] Approved: status={appr_res.status_code}")
            approved = True

        # Print new events
        ev_res = client.get(f"/api/workflow/{run_id}/events")
        if ev_res.status_code == 200:
            for ev in ev_res.json():
                ev_id = f"{ev.get('id')}_{ev.get('timestamp')}_{ev.get('event')}"
                if ev_id not in seen_events:
                    seen_events.add(ev_id)
                    ts = str(ev.get('timestamp', ''))[:19]
                    agent = str(ev.get('agent', ''))
                    event_name = str(ev.get('event', ''))
                    status_str = str(ev.get('status', ''))
                    payload_summary = ""
                    p = ev.get('payload') or {}
                    if 'error' in p:
                        payload_summary = f" error={p['error'][:100]}"
                    elif 'files' in p:
                        payload_summary = f" files={len(p['files'])}"
                    print(f"[{ts}] {agent:12} | {event_name:24} | {status_str:10}{payload_summary}", flush=True)

        if current_status in {"completed", "failed", "cancelled", "interrupted", "timed_out"}:
            final_status = current_status
            print(f"\nWorkflow finished with status: {final_status}, phase: {current_phase}", flush=True)
            break

    time.sleep(3)

print("\n--- Step 4: Verification of Actual Execution ---", flush=True)
run_final = client.get(f"/api/workflow/{run_id}").json()
print("Run Status:", run_final.get("status"))
print("Run Phase:", run_final.get("phase"))
print("Final Output:", json.dumps(run_final.get("final_output", {}), indent=2))

# Inspect files
files_res = client.get(f"/api/projects/{project_id}/files").json()
files = files_res.get("files", [])
print(f"\nGenerated Files ({len(files)} total):")
for f in files:
    print(f" - {f.get('path')} ({f.get('size', 0)} bytes)")

# Inspect evaluation
eval_res = client.get(f"/api/evaluation/{run_id}").json()
print(f"\nEvaluation Results ({len(eval_res)} evaluations):")
for ev in eval_res:
    print(f" - Status: {ev.get('status')}, Failure Class: {ev.get('failure_class')}")
    print(f"   Summary: {ev.get('summary')}")

# Inspect preview
preview_res = client.get(f"/api/workflow/{run_id}/preview/status").json()
print(f"\nPreview Status:")
print(json.dumps(preview_res, indent=2))

# Verify real live preview endpoint
preview_url = preview_res.get("preview_url") or preview_res.get("frontend_url") or preview_res.get("app_url")
backend_url = preview_res.get("backend_url")

if preview_url:
    print(f"\nTesting Live Preview Frontend HTTP GET at {preview_url}...")
    try:
        prev_http = httpx.get(preview_url, timeout=10.0)
        print(f"Live Preview Status Code: {prev_http.status_code}")
        print(f"Live Preview Content-Type: {prev_http.headers.get('content-type')}")
        print(f"Live Preview Body Preview (first 300 chars):\n{prev_http.text[:300]}")
        is_swagger = "swagger" in prev_http.text.lower() or "openapi" in prev_http.text.lower()
        print(f"Is Swagger/Docs UI: {is_swagger} (Should be False for real frontend!)")
    except Exception as e:
        print(f"Live Preview HTTP Error: {e}")

if backend_url:
    print(f"\nTesting Backend API HTTP GET at {backend_url}...")
    try:
        b_http = httpx.get(backend_url, timeout=10.0)
        print(f"Backend API Status Code: {b_http.status_code}")
        print(f"Backend API Body Preview:\n{b_http.text[:300]}")
    except Exception as e:
        print(f"Backend API HTTP Error: {e}")

# Check test results
print(f"\nFinal Test Results from Workflow:")
test_res = run_final.get("final_output", {}).get("test_results") or {}
print(json.dumps(test_res, indent=2))

client.post(f"/api/workflow/{run_id}/preview/stop")
print("\nAutonomous Run Complete.", flush=True)
