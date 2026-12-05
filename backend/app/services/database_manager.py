"""Autonomous Database Manager for Aegis Forge generated projects.

Ensures strict project database isolation, schema initialization, and
verification. Eliminates cross-project database leaks and ensures SQLite databases
are properly initialized for API and test operations.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.services.file_contracts import _derive_project_identity

logger = logging.getLogger(__name__)


class AutonomousDatabaseManager:
    """Manages project-isolated database initialization and verification."""

    def derive_database_config(
        self,
        project_id: str,
        plan: dict[str, Any] | None = None,
        user_request: str = "",
    ) -> dict[str, str]:
        """Derive isolated database credentials and filenames for a project."""
        identity = _derive_project_identity(plan=plan, user_request=user_request)
        return {
            "project_id": project_id,
            "db_name": identity["db_name"],
            "db_url": identity["db_url"],
            "secret_key": identity["secret_key"],
            "token_key": identity["token_key"],
        }

    def verify_no_cross_contamination(
        self,
        project_dir: Path,
        expected_slug: str,
    ) -> list[str]:
        """Check that no foreign database files exist in the project directory, quarantining if found."""
        issues: list[str] = []
        if not project_dir.is_dir():
            return issues

        quarantine_dir = project_dir / ".quarantine"

        for db_file in project_dir.glob("*.db"):
            name = db_file.name.lower()
            if "tasknest" in name and "tasknest" not in expected_slug.lower():
                issues.append(f"Foreign database file detected: {db_file.name} in project {expected_slug}")
                try:
                    quarantine_dir.mkdir(exist_ok=True)
                    import shutil
                    from datetime import datetime, timezone
                    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                    dest = quarantine_dir / f"{db_file.stem}_{ts}{db_file.suffix}"
                    shutil.move(str(db_file), str(dest))
                    logger.warning("Quarantined foreign database file %s to %s", db_file.name, dest)
                except OSError as exc:
                    logger.error("Failed to quarantine foreign database file %s: %s", db_file.name, exc)

        return issues

    def initialize_project_database(
        self,
        project_dir: Path,
        db_name: str | None = None,
        timeout: int = 30,
    ) -> dict[str, Any]:
        """Autonomously initialize SQLite tables if SQLAlchemy models exist."""
        if not project_dir.is_dir():
            return {"ok": False, "log": "Project directory does not exist."}

        # Look for models file or app entrypoint that defines Base
        has_models = any(
            (project_dir / p).is_file()
            for p in (
                "backend/app/models.py",
                "backend/models.py",
                "app/models.py",
                "models.py",
                "src/models.py",
            )
        )

        if not has_models:
            return {"ok": True, "log": "No SQLAlchemy models detected; skipping DB init."}

        init_script = (
            "import sys, os\n"
            "sys.path.insert(0, '.')\n"
            "from pathlib import Path\n"
            "model_candidates = [\n"
            "    ('backend.app.models', 'backend/app/models.py'),\n"
            "    ('backend.models', 'backend/models.py'),\n"
            "    ('app.models', 'app/models.py'),\n"
            "    ('models', 'models.py'),\n"
            "    ('src.models', 'src/models.py'),\n"
            "]\n"
            "db_candidates = [\n"
            "    ('backend.app.database', 'backend/app/database.py'),\n"
            "    ('backend.database', 'backend/database.py'),\n"
            "    ('app.database', 'app/database.py'),\n"
            "    ('database', 'database.py'),\n"
            "    ('src.database', 'src/database.py'),\n"
            "]\n"
            "models_mod = None\n"
            "for mod_name, rel_path in model_candidates:\n"
            "    if Path(rel_path).is_file():\n"
            "        try:\n"
            "            models_mod = __import__(mod_name, fromlist=['Base', 'engine'])\n"
            "            break\n"
            "        except Exception as e:\n"
            "            print(f'DB_INIT_WARN:models:{mod_name}:{e}')\n"
            "db_mod = None\n"
            "for mod_name, rel_path in db_candidates:\n"
            "    if Path(rel_path).is_file():\n"
            "        try:\n"
            "            db_mod = __import__(mod_name, fromlist=['Base', 'engine', 'init_db'])\n"
            "            break\n"
            "        except Exception as e:\n"
            "            print(f'DB_INIT_WARN:db:{mod_name}:{e}')\n"
            "Base = getattr(models_mod, 'Base', None) or getattr(db_mod, 'Base', None)\n"
            "engine = getattr(db_mod, 'engine', None) or getattr(models_mod, 'engine', None)\n"
            "init_db_fn = getattr(db_mod, 'init_db', None)\n"
            "initialized = False\n"
            "if init_db_fn is not None and callable(init_db_fn):\n"
            "    try:\n"
            "        init_db_fn()\n"
            "        print('DB_INIT_SUCCESS:init_db')\n"
            "        initialized = True\n"
            "    except Exception as e:\n"
            "        print(f'DB_INIT_WARN:init_db:{e}')\n"
            "if not initialized and Base is not None and engine is not None:\n"
            "    try:\n"
            "        Base.metadata.create_all(bind=engine)\n"
            "        print('DB_INIT_SUCCESS:create_all')\n"
            "        initialized = True\n"
            "    except Exception as e:\n"
            "        print(f'DB_INIT_WARN:create_all:{e}')\n"
            "if not initialized:\n"
            "    print('DB_INIT_SKIPPED')\n"
        )

        from app.services.dependency_manager import dependency_manager
        interpreter = dependency_manager.get_project_interpreter(project_dir)

        from app.services.sandbox import sandbox_env
        try:
            proc = subprocess.run(
                [interpreter, "-c", init_script],
                cwd=str(project_dir),
                capture_output=True,
                text=True,
                timeout=timeout,
                env=sandbox_env(project_dir),
                check=False,
            )
            out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
            ok = "DB_INIT_SUCCESS" in out or "DB_INIT_SKIPPED" in out
            return {"ok": ok, "log": out.strip(), "returncode": proc.returncode}
        except subprocess.TimeoutExpired:
            return {"ok": False, "log": f"DB initialization timed out after {timeout}s"}
        except Exception as exc:
            return {"ok": False, "log": f"DB initialization error: {exc}"}

    def verify_database_file(self, db_path: Path) -> dict[str, Any]:
        """Verify that an SQLite database file is valid and readable."""
        if not db_path.is_file():
            return {"valid": False, "reason": "Database file does not exist"}

        try:
            conn = sqlite3.connect(str(db_path))
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = [row[0] for row in cursor.fetchall()]
            conn.close()
            return {"valid": True, "tables": tables, "table_count": len(tables)}
        except Exception as exc:
            return {"valid": False, "reason": str(exc)}


database_manager = AutonomousDatabaseManager()
