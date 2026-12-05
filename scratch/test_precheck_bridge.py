import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app.services.precheck import apply_static_import_repairs

proj = Path(__file__).resolve().parent.parent / "generated_projects" / "4e9fef61-fd6c-40aa-8f30-cd0299758338"
print("Testing apply_static_import_repairs on:", proj)
res = apply_static_import_repairs(proj)
print("Changed files:", res.get("changed"))
for n in res.get("notes", []):
    print(" -", n)
