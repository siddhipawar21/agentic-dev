import { toast } from "sonner";

export function notify(event: string) {
  const map: Record<string, () => void> = {
    workflow_started: () => toast.message("Workflow started"),
    "workflow.started": () => toast.message("Workflow started"),
    planner_completed: () => toast.success("Planner completed"),
    "planner.completed": () => toast.success("Planner completed"),
    "plan.awaiting_approval": () => toast.message("Plan ready for review"),
    "plan.approved": () => toast.success("Plan approved"),
    coder_completed: () => toast.success("Coder wrote files"),
    "coder.completed": () => toast.success("Coder wrote files"),
    test_completed: () => toast.message("Tests completed"),
    "test.completed": () => toast.message("Tests completed"),
    review_completed: () => toast.success("Review completed"),
    "reviewer.completed": () => toast.success("Review completed"),
    evaluation_completed: () => toast.message("Evaluation completed"),
    "evaluation.passed": () => toast.success("Evaluation passed"),
    "evaluation.failed": () => toast.error("Evaluation failed"),
    workflow_completed: () => toast.success("Workflow completed"),
    "workflow.completed": () => toast.success("Workflow completed"),
    workflow_failed: () => toast.error("Workflow failed"),
    "workflow.failed": () => toast.error("Workflow failed"),
    reexecution_started: () => toast.message("Re-execution started"),
    "reexecution.started": () => toast.message("Re-execution started"),
    memory_retrieved: () => toast.message("Memory retrieved"),
    "memory.retrieved": () => toast.message("Memory retrieved"),
    "preview.healthy": () => toast.success("Preview healthy"),
    "preview.failed": () => toast.error("Preview failed"),
  };
  map[event]?.();
}
