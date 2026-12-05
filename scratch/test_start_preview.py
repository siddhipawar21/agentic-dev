import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app.runtime.service import runtime_service

project_id = "4e9fef61-fd6c-40aa-8f30-cd0299758338"
print("Starting runtime preview for project:", project_id)
handle = runtime_service.start(project_id, force=True)
print("Start handle:", handle)
status_info = runtime_service.status(project_id)
print("Runtime status:", status_info)
