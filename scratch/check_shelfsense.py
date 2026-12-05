import sqlite3
import json

conn = sqlite3.connect('data/sqlite/episodic.db')
c = conn.cursor()

print("--- PROJECTS ---")
for row in c.execute("SELECT id, name, description, created_at FROM projects WHERE id LIKE '%4a3d%' OR name LIKE '%ShelfSense%'"):
    print(row)

print("\n--- ALL RECENT PROJECTS ---")
for row in c.execute("SELECT id, name, created_at FROM projects ORDER BY created_at DESC LIMIT 10"):
    print(row)

print("\n--- WORKFLOW RUNS ---")
for row in c.execute("SELECT id, project_id, status, phase, iteration_count, error_message, created_at FROM workflow_runs WHERE id LIKE '%4a3d%' OR project_id LIKE '%4a3d%'"):
    print(row)

print("\n--- ALL RECENT RUNS ---")
for row in c.execute("SELECT id, project_id, status, phase, iteration_count, error_message, created_at FROM workflow_runs ORDER BY created_at DESC LIMIT 10"):
    print(row)
