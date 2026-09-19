import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any


class StructuredFormatter(logging.Formatter):
    SENSITIVE = ("api_key", "apikey", "token", "authorization", "password", "secret")

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": getattr(record, "event", record.getMessage()),
            "status": getattr(record, "status", None),
            "project_id": getattr(record, "project_id", None),
            "run_id": getattr(record, "run_id", None),
            "session_id": getattr(record, "session_id", None),
            "agent": getattr(record, "agent", None),
        }
        if record.exc_info:
            payload["error"] = self.formatException(record.exc_info)
        extra = getattr(record, "extra_data", None)
        if isinstance(extra, dict):
            payload["data"] = self._redact(extra)
        return json.dumps({k: v for k, v in payload.items() if v is not None})

    def _redact(self, data: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in data.items():
            if any(s in k.lower() for s in self.SENSITIVE):
                out[k] = "[REDACTED]"
            else:
                out[k] = v
        return out


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(StructuredFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("chromadb").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.INFO)


def log_event(logger: logging.Logger, event: str, **ctx: Any) -> None:
    logger.info(
        event,
        extra={
            "event": event,
            "status": ctx.pop("status", None),
            "project_id": ctx.pop("project_id", None),
            "run_id": ctx.pop("run_id", None),
            "session_id": ctx.pop("session_id", None),
            "agent": ctx.pop("agent", None),
            "extra_data": ctx or None,
        },
    )
