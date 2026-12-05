import sqlite3, json
conn = sqlite3.connect('data/sqlite/episodic.db')
cur = conn.cursor()
cur.execute("SELECT plan FROM workflow_runs WHERE id='2467e028-8532-42a0-8275-0c5d2169fd81'")
row = cur.fetchone()
if row and row[0]:
    data = json.loads(row[0])
    print(json.dumps(data, indent=2))
