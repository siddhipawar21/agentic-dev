import sqlite3
import json

conn = sqlite3.connect('data/sqlite/episodic.db')
c = conn.cursor()

run_id = '4a3d7c84-0fb9-4f73-bf5b-62d2122cb288'

print("=== CODER OUTPUTS IN RUN ===")
c.execute("SELECT iteration, output FROM agent_outputs WHERE run_id = ? AND agent = 'coder' ORDER BY iteration ASC", (run_id,))
for row in c.fetchall():
    it, out_str = row
    data = json.loads(out_str) if out_str else {}
    print(f"\n--- CODER ITERATION {it} ---")
    print("Generation status:", data.get("generation_status"))
    print("Files created:", data.get("files_created"))
    print("Files modified:", data.get("files_modified"))
    print("Missing required:", data.get("missing_required_files"))
    print("Errors:", data.get("errors"))
    print("Syntax errors:", data.get("syntax_errors"))
