import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
sys.path.insert(0, str(Path("backend").resolve()))
from app.models.db import AgentEvent, get_db

db = get_db()
evs = db.query(AgentEvent).filter(AgentEvent.run_id == '66fcea9d-676c-48cd-8419-e72607d1baf7').all()
for e in evs:
    print(f"{e.agent} | {e.event} | {e.status} | {str(e.payload)[:140]}")
