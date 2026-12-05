import { displayedOperation, isTerminalRun, parseServerTime, progressView, shouldPollRun, stageMarks } from "./run-progress";
import { agentPipelineStates, previewIsBlocked, previewIsReady } from "./workflow-visual";
import { mapTaskUiState, normalizeCoderWorkerSummary } from "../components/coder-workers-panel";

function assert(condition: unknown, message: string) {
  if (!condition) throw new Error(message);
}

const planning = stageMarks("PLANNING", "running");
assert(planning[0] === "complete" && planning[1] === "complete" && planning[2] === "active", "plan is the active stage");
assert(planning.slice(3).every((mark) => mark === "pending"), "later stages stay pending");

const failed = progressView({
  phase: "FAILED",
  status: "failed",
  events: [{ agent: "planner", event: "planner.failed", status: "FAILED", payload: { error: "The plan was truncated." } }],
  elapsedSeconds: 3,
});
assert(failed.marks[2] === "failed", "planner failure is marked failed");
assert(failed.marks[4] === "pending", "coder is not marked complete after a planner failure");
assert(failed.message.toLowerCase().includes("failed"), "failure copy is shown");
assert(failed.terminal, "failed run is terminal");
assert(shouldPollRun("failed", "FAILED") === false, "polling stops after failure");

// Evaluation failure attribution test
const evalFailedStates = agentPipelineStates(
  "EVALUATION_FAILED",
  "failed",
  [{ agent: "system", event: "evaluation.failed", status: "FAILED" }],
);
assert(evalFailedStates.evaluation === "FAILED", "evaluation agent is marked failed");
assert(evalFailedStates.planner === "COMPLETED", "planner is not blamed for evaluation failure");
assert(evalFailedStates.coder === "COMPLETED", "coder is completed when evaluation fails");

const evalStageMarks = stageMarks("EVALUATION_FAILED", "failed");
assert(evalStageMarks[7] === "failed", "evaluation stage mark is failed on evaluation failure");
assert(evalStageMarks[0] === "complete" && evalStageMarks[2] === "complete", "early stages remain complete");

const working = progressView({ phase: "PLANNING", status: "running", elapsedSeconds: 0 });
const later = progressView({ phase: "PLANNING", status: "running", elapsedSeconds: 8 });
assert(working.message === later.message, "planning copy stays on the actual stage");
assert(working.message.toLowerCase().includes("plan"), "planning copy names the plan");
assert(shouldPollRun("running", "PLANNING"), "polling continues during planning");
assert(isTerminalRun("running", "STARTING_PREVIEW") === false, "preview startup is not terminal");
assert(shouldPollRun("completed", "COMPLETED") === false, "polling stops when the run completes");

const retry = progressView({
  phase: "REEXECUTING",
  status: "running",
  iteration: 1,
  elapsedSeconds: 2,
});
assert(retry.retrying, "re-execution is shown as a retry");
assert(retry.message.toLowerCase().includes("retrying"), "retry copy is used");
assert(!retry.message.toLowerCase().includes("temporary provider"), "a resume is not described as a provider error");
assert(retry.marks[4] === "active", "retry stays on the code stage");
assert(retry.activity !== "workflow_completed", "a running retry does not surface an old completion event");

const staleCompletion = progressView({
  phase: "REEXECUTING",
  status: "running",
  events: [{ event: "workflow_completed", status: "COMPLETED" }, { event: "coder.started", status: "RUNNING" }],
});
assert(staleCompletion.activity === "coder.started", "the newest real activity wins over an old completion");

const timedOut = progressView({ phase: "TIMED_OUT", status: "timed_out", elapsedSeconds: 30 });
assert(timedOut.terminal, "a timeout is terminal");
assert(timedOut.message.toLowerCase().includes("timed out"), "timeout copy is explicit");
assert(shouldPollRun("timed_out", "TIMED_OUT") === false, "polling stops after a timeout");

const cancelling = progressView({ phase: "CANCELLING", status: "running" });
assert(!cancelling.terminal, "cancellation in progress is not finished");
assert(cancelling.message.toLowerCase().includes("cancellation"), "cancellation progress is visible");

const cancelled = progressView({ phase: "CANCELLED", status: "cancelled" });
assert(cancelled.terminal, "cancelled is terminal");
assert(cancelled.message.toLowerCase().includes("cancelled"), "cancelled copy is explicit");

const quota = progressView({
  phase: "REEXECUTING",
  status: "running",
  iteration: 2,
  error: "Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day.",
});
assert(!quota.retrying, "an exhausted daily quota is not shown as a temporary retry");
assert(quota.message.toLowerCase().includes("daily limit"), "the quota message names the daily limit");
assert(quota.message.toLowerCase().includes("add credits"), "the quota message names the corrective action");

const credits = progressView({
  phase: "FAILED",
  status: "failed",
  error: "The provider account does not have enough credits for this model. A paid model was not selected.",
});
assert(credits.message.toLowerCase().includes("enough credits"), "insufficient credits stay distinct from the daily free-model limit");
assert(!credits.message.toLowerCase().includes("daily limit"), "a credits error is not described as the daily free-model limit");
assert(!credits.retrying, "insufficient credits are not shown as a temporary retry");

const repairStoppedByCoder = progressView({
  phase: "FAILED",
  status: "failed",
  events: [
    { agent: "planner", event: "plan.awaiting_approval", status: "COMPLETED" },
    { agent: "tester", event: "test.completed", status: "FAILED" },
    { agent: "evaluation", event: "evaluation.failed", status: "FAIL" },
    { agent: "coder", event: "coder_completed", status: "FAILED" },
    { agent: "system", event: "workflow.failed", status: "failed" },
  ],
});
assert(repairStoppedByCoder.stage === "CODE", "a later coder failure is the failed stage");
assert(repairStoppedByCoder.marks[0] === "complete", "request is not marked failed after the coder stops");
assert(repairStoppedByCoder.marks[4] === "failed", "code is the failed stage");
assert(
  displayedOperation(
    "Evaluation failed",
    "Coder failed: manifest for project failed schema validation: Manifest must be a JSON object with a files list",
  ) === "Coder failed",
  "a coder manifest error is not labeled as an evaluation failure",
);

const repairStates = agentPipelineStates("FAILED", "failed", [
  { agent: "planner", event: "plan.awaiting_approval", status: "COMPLETED" },
  { agent: "tester", event: "test.completed", status: "FAILED" },
  { agent: "evaluation", event: "evaluation.failed", status: "FAIL" },
  { agent: "coder", event: "coder_completed", status: "FAILED" },
  { agent: "system", event: "workflow.failed", status: "failed" },
]);
assert(repairStates.planner === "COMPLETED", "planner stays complete when the coder stops the repair");
assert(repairStates.coder === "FAILED", "coder is the failed agent");
assert(repairStates.tester === "WAITING" && repairStates.evaluation === "WAITING", "later stages of this attempt stay waiting");

const coderFailed = agentPipelineStates("FAILED", "failed", [
  { agent: "coder", event: "coder.failed", status: "FAILED" },
]);
assert(coderFailed.planner === "COMPLETED", "a coder failure keeps the planner complete");
assert(coderFailed.coder === "FAILED", "the coder is the failed stage");
assert(coderFailed.tester === "WAITING" && coderFailed.reviewer === "WAITING", "later stages stay waiting");
assert(coderFailed.evaluation === "WAITING", "evaluation is not marked failed when the coder failed");

const reexecuting = agentPipelineStates("REEXECUTING", "running");
assert(reexecuting.planner === "COMPLETED", "planner stays complete during a coder retry");
assert(reexecuting.coder === "RUNNING", "coder is the active stage");
assert(reexecuting.tester === "WAITING" && reexecuting.reviewer === "WAITING", "later stages are not shown complete");
assert(reexecuting.evaluation === "WAITING", "evaluation waits until it runs again");

const evaluated = agentPipelineStates("EVALUATION_FAILED", "running", [
  { agent: "coder", event: "coder_completed", status: "COMPLETED" },
  { agent: "tester", event: "test_completed", status: "FAILED" },
  { agent: "evaluation", event: "evaluation.failed", status: "FAIL" },
]);
assert(evaluated.coder === "COMPLETED", "coder stays complete after it finished");
assert(evaluated.reviewer === "WAITING", "a skipped reviewer is not marked complete");
assert(evaluated.evaluation === "FAILED", "evaluation shows the failed check");

const activity = progressView({
  phase: "EVALUATION_FAILED",
  status: "running",
  iteration: 2,
  events: [
    { agent: "coder", event: "coder_started", status: "RUNNING" },
    { agent: "coder", event: "coder_completed", status: "COMPLETED" },
    { agent: "evaluation", event: "evaluation.failed", status: "FAIL" },
  ],
});
assert(activity.activity === "evaluation.failed", "latest activity follows the persisted evaluation failure");

const historicalQuota = progressView({
  phase: "FAILED",
  status: "failed",
  iteration: 12,
  error: "Coder failed: manifest for project was not valid JSON. completion_tokens=224 finish_reason=stop",
  events: [
    { event: "coder.failed", status: "FAILED", payload: { error: "free-models-per-day" } },
    { event: "workflow.failed", status: "failed" },
  ],
});
assert(historicalQuota.message.toLowerCase().includes("failed"), "a later JSON failure stays a workflow failure");
assert(!historicalQuota.message.toLowerCase().includes("daily limit"), "an older quota payload does not replace the current error");

const resumed = progressView({
  phase: "REEXECUTING",
  status: "running",
  iteration: 2,
  events: [
    { event: "workflow.failed", status: "failed" },
    { event: "workflow.resumed", status: "RUNNING" },
  ],
});
assert(resumed.activity === "workflow.resumed", "a resume replaces an older workflow.failed activity");
assert(resumed.message.toLowerCase().includes("retrying"), "an active re-execution says it is retrying");
assert(previewIsBlocked("EVALUATION_FAILED", "running"), "a failed evaluation does not open preview");
assert(previewIsReady("PREVIEW_RUNNING", "completed"), "a healthy preview phase can be shown");
assert(previewIsReady("EVALUATION_FAILED", "running") === false, "evaluation failure is not preview-ready");

const naive = parseServerTime("2026-10-17 13:34:33");
const aware = parseServerTime("2026-10-17T13:34:33Z");
assert(Number.isFinite(naive) && naive === aware, "timestamps without a zone are read as UTC");

const timedOutEvents = [
  { agent: "planner", event: "planner.completed", status: "COMPLETED" },
  { agent: "coder", event: "coder.started", status: "RUNNING" },
  { agent: "coder", event: "coder.timed_out", status: "FAILED" },
];
const timedOutView = progressView({
  phase: "TIMED_OUT",
  status: "timed_out",
  events: timedOutEvents,
});
assert(timedOutView.marks[4] === "failed", "coder timeout marks the CODE stage as failed");
assert(timedOutView.marks[2] === "complete", "coder timeout preserves completed PLAN stage");
const timedOutPipeline = agentPipelineStates("TIMED_OUT", "timed_out", timedOutEvents);
assert(timedOutPipeline.planner === "COMPLETED", "planner stays COMPLETED when coder times out");
assert(timedOutPipeline.coder === "FAILED", "coder becomes FAILED when coder times out");

const multiWorkerSummary = normalizeCoderWorkerSummary({
  stage_deadline_seconds: 180,
  elapsed_seconds: 32,
  remaining_seconds: 148,
  max_workers: 3,
  active_worker_count: 2,
  workers: [
    {
      worker_id: "worker-1-foundation",
      title: "Worker 1 — Backend Foundation",
      role: "backend_foundation",
      assigned_task: "app/models.py",
      task_id: "task-01",
      status: "completed",
      ui_state: "",
      elapsed_ms: 4200,
    },
    {
      worker_id: "worker-2-logic",
      title: "Worker 2 — Business Logic",
      role: "business_logic",
      assigned_task: "app/scoring.py",
      task_id: "task-02",
      status: "waiting_for_provider",
      ui_state: "",
      current_request: "Requesting app/scoring.py",
      elapsed_ms: 8100,
    },
    {
      worker_id: "worker-3-api",
      title: "Worker 3 — API and Integration",
      role: "api_integration",
      assigned_task: "app/main.py",
      task_id: "task-03",
      status: "recovering",
      ui_state: "",
      current_request: "Retry 2 for app/main.py",
      elapsed_ms: 12400,
    },
  ],
  tasks: [
    { task_id: "task-01", path: "app/models.py", worker_id: "worker-1-foundation", worker_title: "Worker 1", worker_role: "backend_foundation", status: "completed" },
    { task_id: "task-02", path: "app/scoring.py", worker_id: "worker-2-logic", worker_title: "Worker 2", worker_role: "business_logic", status: "waiting_for_provider" },
    { task_id: "task-03", path: "app/main.py", worker_id: "worker-3-api", worker_title: "Worker 3", worker_role: "api_integration", status: "recovering" },
  ],
  completed_files: ["app/models.py"],
  failed_files: [],
  repair_attempts: 1,
  checkpoint_status: "saved",
  integration_test_status: "testing",
});
assert(multiWorkerSummary !== null, "multi-worker summary normalizes when active workers exist");
assert(multiWorkerSummary?.active_worker_count === 2, "active worker count is preserved");
assert(multiWorkerSummary?.workers?.[0]?.ui_state === "Completed", "completed worker maps to Completed");
assert(multiWorkerSummary?.workers?.[1]?.ui_state === "Waiting for provider", "waiting_for_provider maps to Waiting for provider");
assert(multiWorkerSummary?.workers?.[2]?.ui_state === "Recovering", "recovering maps to Recovering");
assert(mapTaskUiState("integrating") === "Integrating", "integrating state is distinguished");
assert(mapTaskUiState("testing") === "Testing", "testing state is distinguished");
assert(mapTaskUiState("checkpointing") === "Checkpointing", "checkpointing state is distinguished");

console.log("run-progress tests passed");
