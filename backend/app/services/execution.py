"""In-process controls for a workflow that is executing in this backend.

The database remains the status users see after a refresh or restart.
This registry only answers whether a live worker exists right now, and it
carries the cancellation signal into code that is running on a worker thread.
"""

from __future__ import annotations

import contextvars
import threading
from dataclasses import dataclass, field


@dataclass
class RunControl:
    stop: threading.Event = field(default_factory=threading.Event)
    reason: str = ""
    task_active: bool = False


_controls: dict[str, RunControl] = {}
_guard = threading.Lock()
_worker_generation: contextvars.ContextVar[tuple[str, int] | None] = contextvars.ContextVar(
    "worker_generation",
    default=None,
)
_execution_mode: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "execution_mode",
    default=None,
)


def control_for(run_id: str) -> RunControl:
    with _guard:
        ctrl = _controls.get(run_id)
        if ctrl is None:
            ctrl = RunControl()
            _controls[run_id] = ctrl
        return ctrl


def bind_run(run_id: str) -> RunControl:
    ctrl = control_for(run_id)
    ctrl.task_active = True
    return ctrl


def unbind_run(run_id: str) -> None:
    ctrl = control_for(run_id)
    ctrl.task_active = False


def is_active(run_id: str) -> bool:
    with _guard:
        ctrl = _controls.get(run_id)
        return bool(ctrl and ctrl.task_active)


def touch_run_heartbeat(identity: tuple[str, int] | None = None) -> None:
    """Refresh the heartbeat for this worker only.

    A newer retry has a different generation, so an old model call cannot
    keep that newer run looking alive. Callers on a plain thread pass the
    identity captured from the workflow task, because threads do not inherit
    context variables.
    """
    current = identity or _worker_generation.get()
    if not current:
        return
    run_id, generation = current
    from datetime import datetime, timezone

    from app.graph.phases import TERMINAL_STATUSES
    from app.models.db import WorkflowRun, get_db

    db = get_db()
    try:
        run = db.get(WorkflowRun, run_id)
        if not run or run.status in TERMINAL_STATUSES:
            return
        if int(getattr(run, "worker_generation", 0) or 0) != int(generation):
            return
        run.last_heartbeat_at = datetime.now(timezone.utc)
        db.commit()
    finally:
        db.close()


class _Heartbeat:
    def __enter__(self):
        import threading

        self._stop = threading.Event()
        identity = _worker_generation.get()

        def loop() -> None:
            while not self._stop.wait(10):
                try:
                    touch_run_heartbeat(identity)
                except Exception:
                    return

        touch_run_heartbeat(identity)
        self._thread = threading.Thread(target=loop, name="llm-heartbeat", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc):
        self._stop.set()
        return False


def llm_heartbeat():
    """Keep a run alive while a model request is in flight."""
    return _Heartbeat()


def request_stop(run_id: str, reason: str) -> None:
    ctrl = control_for(run_id)
    if reason:
        ctrl.reason = reason
    ctrl.stop.set()


def clear_stop(run_id: str) -> None:
    ctrl = control_for(run_id)
    ctrl.stop.clear()
    ctrl.reason = ""


def stop_reason(run_id: str) -> str:
    with _guard:
        ctrl = _controls.get(run_id)
        return ctrl.reason if ctrl else ""


def stop_requested(run_id: str) -> bool:
    with _guard:
        ctrl = _controls.get(run_id)
        return bool(ctrl and ctrl.stop.is_set())


def bind_worker_generation(run_id: str, generation: int) -> contextvars.Token:
    """Mark this task, and threads it starts, as one workflow attempt."""
    return _worker_generation.set((run_id, int(generation)))


def reset_worker_generation(token: contextvars.Token) -> None:
    _worker_generation.reset(token)


def bind_execution_mode(mode: str | None) -> contextvars.Token:
    """Select demo or real model calls for this workflow attempt."""
    cleaned = (mode or "").strip().lower()
    return _execution_mode.set(cleaned or None)


def reset_execution_mode(token: contextvars.Token) -> None:
    _execution_mode.reset(token)


def current_execution_mode() -> str | None:
    return _execution_mode.get()


def current_worker_generation(run_id: str) -> int | None:
    current = _worker_generation.get()
    if current and current[0] == run_id:
        return int(current[1])
    return None
