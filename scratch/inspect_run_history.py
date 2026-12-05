import sqlite3
import json
from pathlib import Path

conn = sqlite3.connect('data/sqlite/episodic.db')
c = conn.cursor()

run_id = '4a3d7c84-0fb9-4f73-bf5b-62d2122cb288'
proj_id = '8128e043-8116-43b7-adfd-dc96efc45b06'

print("=== WORKFLOW RUN DETAILS ===")
c.execute("SELECT id, project_id, status, phase, iteration_count, plan_approved, error_message, current_operation, latest_diagnostic, timeout_deadline, created_at, completed_at FROM workflow_runs WHERE id = ?", (run_id,))
row = c.fetchone()
print(dict(zip([d[0] for d in c.description], row)))

print("\n=== EVALUATION RESULTS ===")
c.execute("SELECT id, run_id, iteration, status, score, failures, feedback, criteria, created_at FROM evaluation_results WHERE run_id = ? ORDER BY iteration ASC", (run_id,))
for row in c.fetchall():
    d = dict(zip([col[0] for col in c.description], row))
    print(f"Iteration {d['iteration']}: status={d['status']}, score={d['score']}")
    print(f"  Failures: {d['failures']}")
    print(f"  Feedback: {d['feedback']}")
    print()

print("\n=== AGENT OUTPUTS ===")
c.execute("SELECT agent, iteration, created_at FROM agent_outputs WHERE run_id = ? ORDER BY id ASC", (run_id,))
for row in c.fetchall():
    print(row)

print("\n=== AGENT EVENTS (FAILURES / COMPLETED / REPAIRS) ===")
c.execute("SELECT agent, event, status, iteration, payload, created_at FROM agent_events WHERE run_id = ? ORDER BY id ASC", (run_id,))
for row in c.fetchall():
    agent, event, status, it, payload_str, created_at = row
    p = json.loads(payload_str) if payload_str else {}
    err = p.get('error') or p.get('failures') or p.get('issues') or p.get('summary') or p.get('reason')
    print(f"[{created_at}] it={it} agent={agent} event={event} status={status}")
    if err:
        print(f"   detail: {str(err)[:200]}")
