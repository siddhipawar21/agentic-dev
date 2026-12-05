import sqlite3
import json

conn = sqlite3.connect('data/sqlite/episodic.db')
c = conn.cursor()

run_id = '4a3d7c84-0fb9-4f73-bf5b-62d2122cb288'

c.execute("SELECT iteration, output FROM agent_outputs WHERE run_id = ? AND agent = 'tester' ORDER BY iteration ASC", (run_id,))
for row in c.fetchall():
    it, out_str = row
    data = json.loads(out_str) if out_str else {}
    print(f"\n--- TESTER ITERATION {it} ---")
    print("Status:", data.get("status"))
    print("Failure class:", data.get("failure_class"))
    print("Affected files:", data.get("affected_files"))
    print("Errors:", data.get("errors"))
    print("Cause:", data.get("cause"))
