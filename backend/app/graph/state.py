from typing import Any, TypedDict


class WorkflowState(TypedDict, total=False):
    user_request: str
    project_name: str
    description: str
    project_id: str
    session_id: str
    run_id: str
    requirements: str
    technology_preferences: str
    evaluation_criteria: str
    retrieved_memory: dict[str, Any]
    plan: dict[str, Any]
    generated_files: list[str]
    coder_result: dict[str, Any]
    test_results: dict[str, Any]
    review_results: dict[str, Any]
    evaluation_result: dict[str, Any]
    feedback: dict[str, Any]
    iteration_count: int
    max_iterations: int
    reexecution_target: str
    final_output: dict[str, Any]
    status: str
    demo_mode: bool
    cancelled: bool
    last_error: str
    skip_to: str
    demo_scenario: str
    plan_approved: bool
    phase: str
    approval_notes: str
    last_failure_signature: str
    identical_failure_count: int
    repair_history: list[dict[str, Any]]
    dependencies_installed: list[str]
    database_config: dict[str, Any]
    preview_status: dict[str, Any]
    verification_results: dict[str, Any]
    self_healing_log: list[dict[str, Any]]
