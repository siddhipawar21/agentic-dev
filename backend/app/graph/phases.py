from __future__ import annotations

RECEIVED = "RECEIVED"
MEMORY_RETRIEVED = "MEMORY_RETRIEVED"
PLANNING = "PLANNING"
AWAITING_PLAN_APPROVAL = "AWAITING_PLAN_APPROVAL"
PLAN_APPROVED = "PLAN_APPROVED"
CODING = "CODING"
CODE_GENERATED = "CODE_GENERATED"
TESTING = "TESTING"
TESTED = "TESTED"
REVIEWING = "REVIEWING"
REVIEWED = "REVIEWED"
EVALUATING = "EVALUATING"
EVALUATION_FAILED = "EVALUATION_FAILED"
FEEDBACK_GENERATED = "FEEDBACK_GENERATED"
REEXECUTING = "REEXECUTING"
EVALUATION_PASSED = "EVALUATION_PASSED"
STARTING_PREVIEW = "STARTING_PREVIEW"
PREVIEW_RUNNING = "PREVIEW_RUNNING"
COMPLETED = "COMPLETED"
FAILED = "FAILED"
CANCELLED = "CANCELLED"
CANCELLING = "CANCELLING"
TIMED_OUT = "TIMED_OUT"
INTERRUPTED = "INTERRUPTED"

# 15-Stage Granular Completion Pipeline
REQUIREMENTS_UNDERSTOOD = "REQUIREMENTS_UNDERSTOOD"
ARCHITECTURE_PLANNED = "ARCHITECTURE_PLANNED"
FRONTEND_GENERATED = "FRONTEND_GENERATED"
BACKEND_GENERATED = "BACKEND_GENERATED"
DEPENDENCIES_INSTALLED = "DEPENDENCIES_INSTALLED"
DATABASE_INITIALIZED = "DATABASE_INITIALIZED"
FRONTEND_RUNNING = "FRONTEND_RUNNING"
BACKEND_RUNNING = "BACKEND_RUNNING"
PREVIEW_AVAILABLE = "PREVIEW_AVAILABLE"
API_INTEGRATION_VERIFIED = "API_INTEGRATION_VERIFIED"
BACKEND_TESTS_PASSED = "BACKEND_TESTS_PASSED"
FRONTEND_TESTS_PASSED = "FRONTEND_TESTS_PASSED"
BROWSER_JOURNEY_PASSED = "BROWSER_JOURNEY_PASSED"
BUILD_PASSED = "BUILD_PASSED"
FULLY_VERIFIED = "FULLY_VERIFIED"

COMPLETION_STAGES = [
    REQUIREMENTS_UNDERSTOOD,
    ARCHITECTURE_PLANNED,
    FRONTEND_GENERATED,
    BACKEND_GENERATED,
    DEPENDENCIES_INSTALLED,
    DATABASE_INITIALIZED,
    FRONTEND_RUNNING,
    BACKEND_RUNNING,
    PREVIEW_AVAILABLE,
    API_INTEGRATION_VERIFIED,
    BACKEND_TESTS_PASSED,
    FRONTEND_TESTS_PASSED,
    BROWSER_JOURNEY_PASSED,
    BUILD_PASSED,
    FULLY_VERIFIED,
]

TERMINAL = {COMPLETED, FAILED, CANCELLED, TIMED_OUT, INTERRUPTED}
TERMINAL_STATUSES = {"completed", "failed", "cancelled", "timed_out", "interrupted"}
ACTIVE_RUN_STATUSES = {"queued", "running", "awaiting_plan_approval"}
RESUMABLE_STATUSES = {"failed", "timed_out", "interrupted"}

# Explicit resume is the only path from a failed, timed-out, or interrupted run
# back to running. Cancelled and completed runs stay terminal.
_TRANSITIONS: dict[str, set[str]] = {
    "queued": {"running", "cancelled", "interrupted", "failed"},
    "running": {
        "running",
        "awaiting_plan_approval",
        "evaluation_passed",
        "completed",
        "failed",
        "cancelled",
        "timed_out",
        "interrupted",
    },
    "awaiting_plan_approval": {"running", "cancelled", "failed", "interrupted"},
    "evaluation_passed": {"running", "completed", "failed", "cancelled", "timed_out"},
    "failed": set(),
    "timed_out": set(),
    "interrupted": set(),
    "cancelled": set(),
    "completed": set(),
}


def transition_allowed(current: str, new: str, *, explicit_resume: bool = False) -> bool:
    """Reject invalid workflow status changes.

    A failed, timed-out, or interrupted run can enter ``running`` only when
    the caller is performing a supported retry or resume.
    """
    current_name = (current or "").strip().lower()
    new_name = (new or "").strip().lower()
    if not new_name or new_name == current_name:
        return True
    if explicit_resume and current_name in RESUMABLE_STATUSES and new_name == "running":
        return True
    return new_name in _TRANSITIONS.get(current_name, set())
