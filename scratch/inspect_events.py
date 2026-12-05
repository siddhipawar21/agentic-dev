import sqlite3
import json

conn = sqlite3.connect('data/sqlite/episodic.db')
c = conn.cursor()

run_id = '4a3d7c84-0fb9-4f73-bf5b-62d2122cb288'
c.execute("SELECT agent, event, status, iteration, payload, timestamp FROM agent_events WHERE run_id = ? ORDER BY id ASC", (run_id,))
for row in c.fetchall():
    agent, event, status, it, payload_str, ts = row
    p = json.loads(payload_str) if payload_str and isinstance(payload_str, str) else {}
    if not isinstance(p, dict):
        p = {}
    err = p.get('error') or p.get('failures') or p.get('issues') or p.get('summary') or p.get('reason') or p.get('reexecution_target')
    print(f"[{ts}] it={it} agent={agent} event={event} status={status} -> {str(err)[:120]}")
