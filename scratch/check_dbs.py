import sqlite3
import glob

print("--- Searching SQLite DBs ---")
for db_path in glob.glob("**/*.db", recursive=True):
    try:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [r[0] for r in cur.fetchall()]
        print(f"{db_path}: {len(tables)} tables -> {tables[:4]}")
        conn.close()
    except Exception as e:
        print(f"{db_path}: error {e}")
