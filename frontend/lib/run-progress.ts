export const PROGRESS_STAGES = [
  "REQUEST",
  "MEMORY",
  "PLAN",
  "APPROVAL",
  "CODE",
  "TEST",
  "REVIEW",
  "EVALUATION",
  "PREVIEW",
] as const;

export const COMPLETION_STAGES_15 = [
  "REQUIREMENTS_UNDERSTOOD",
  "ARCHITECTURE_PLANNED",
  "FRONTEND_GENERATED",
  "BACKEND_GENERATED",
  "DEPENDENCIES_INSTALLED",
  "DATABASE_INITIALIZED",
  "FRONTEND_RUNNING",
  "BACKEND_RUNNING",
  "PREVIEW_AVAILABLE",
  "API_INTEGRATION_VERIFIED",
  "BACKEND_TESTS_PASSED",
  "FRONTEND_TESTS_PASSED",
  "BROWSER_JOURNEY_PASSED",
  "BUILD_PASSED",
  "FULLY_VERIFIED",
] as const;

export type ProgressStage = (typeof PROGRESS_STAGES)[number];
export type CompletionStage15 = (typeof COMPLETION_STAGES_15)[number];
export type StageMark = "complete" | "active" | "pending" | "failed";

type PhasePosition = { index: number; done: boolean };

const PHASE_POSITION: Record<string, PhasePosition> = {
  RECEIVED: { index: 0, done: false },
  MEMORY_RETRIEVED: { index: 1, done: true },
  PLANNING: { index: 2, done: false },
  AWAITING_PLAN_APPROVAL: { index: 3, done: false },
  PLAN_APPROVED: { index: 3, done: true },
  CODING: { index: 4, done: false },
  CODE_GENERATED: { index: 4, done: true },
  TESTING: { index: 5, done: false },
  TESTED: { index: 5, done: true },
  REVIEWING: { index: 6, done: false },
  REVIEWED: { index: 6, done: true },
  EVALUATING: { index: 7, done: false },
  EVALUATION_FAILED: { index: 7, done: false },
  FEEDBACK_GENERATED: { index: 7, done: true },
  REEXECUTING: { index: 4, done: false },
  EVALUATION_PASSED: { index: 7, done: true },
  STARTING_PREVIEW: { index: 8, done: false },
  PREVIEW_RUNNING: { index: 8, done: true },
  COMPLETED: { index: 8, done: true },
  FAILED: { index: 0, done: false },
  CANCELLED: { index: 0, done: false },
  CANCELLING: { index: 0, done: false },
  TIMED_OUT: { index: 0, done: false },
  INTERRUPTED: { index: 0, done: false },
};

const MESSAGES: Record<string, string> = {
  queued: "Getting the workflow ready.",
  memory: "Checking what this project already knows.",
  plan: "Let's turn your requirements into a clear implementation plan.",
  approval: "The plan is ready for approval.",
  code: "Your app is coming together, one file at a time.",
  test: "Checking the generated application.",
  review: "Reviewing the implementation for potential issues.",
  evaluation: "Running the configured evaluation checks.",
  preview: "Preparing the application preview.",
  retry: "Retrying the coder from the saved project.",
  done: "The workflow finished. Open the preview when it is available.",
  failed: "The workflow failed. Open diagnostics to see why.",
  cancelling: "Cancellation is in progress. The current request is stopping, and no further agents will start.",
  cancelled: "The workflow was cancelled. Your saved work is preserved.",
  timedOut: "The workflow timed out while waiting for the model provider. Your previously saved files are preserved.",
  interrupted: "The workflow was interrupted. Saved work is preserved.",
};

const STAGE_AGENT = ["system", "memory", "planner", "planner", "coder", "tester", "reviewer", "evaluation", "preview"];

export type ProgressEvent = {
  agent?: string;
  event?: string;
  status?: string;
  payload?: Record<string, unknown> | null;
};

export function normalizeRunPhase(phase?: string | null, status?: string | null): string {
  const value = (phase || "").toUpperCase();
  if (value) return value;
  const current = (status || "").toLowerCase();
  if (current === "queued") return "RECEIVED";
  if (current === "failed") return "FAILED";
  if (current === "cancelled") return "CANCELLED";
  if (current === "timed_out") return "TIMED_OUT";
  if (current === "interrupted") return "INTERRUPTED";
  if (current === "completed") return "COMPLETED";
  if (current === "awaiting_plan_approval") return "AWAITING_PLAN_APPROVAL";
  return "IDLE";
}

export function parseServerTime(value?: string | null): number {
  if (!value) return Number.NaN;
  const text = value.trim();
  if (!text) return Number.NaN;
  const hasZone = /(?:z|[+-]\d{2}:\d{2})$/i.test(text);
  const normalized = text.includes("T") ? text : text.replace(" ", "T");
  return Date.parse(hasZone ? normalized : `${normalized}Z`);
}

export function isTerminalRun(status?: string | null, phase?: string | null): boolean {
  const current = normalizeRunPhase(phase, status);
  if (current === "CANCELLING" || current === "STARTING_PREVIEW" || current === "CODING" || current === "PLANNING" || current === "TESTING" || current === "REVIEWING" || current === "EVALUATING" || current === "REEXECUTING") {
    return false;
  }
  const name = (status || "").toLowerCase();
  return (
    current === "FAILED" ||
    current === "CANCELLED" ||
    current === "COMPLETED" ||
    current === "PREVIEW_RUNNING" ||
    current === "TIMED_OUT" ||
    current === "INTERRUPTED" ||
    name === "failed" ||
    name === "cancelled" ||
    name === "completed" ||
    name === "timed_out" ||
    name === "interrupted"
  );
}

export function shouldPollRun(status?: string | null, phase?: string | null): boolean {
  return !isTerminalRun(status, phase);
}

export function displayedOperation(operation?: string | null, error?: string | null): string {
  const text = (error || "").trim().toLowerCase();
  if (text.startsWith("coder failed")) return "Coder failed";
  if (text.startsWith("planner failed")) return "Planner failed";
  if (text.startsWith("tester failed")) return "Tester failed";
  return (operation || "").trim();
}

export function failureStageIndex(events: ProgressEvent[]): number | null {
  const failed = [...events].reverse().find((event) => {
    const agent = (event.agent || "").toLowerCase();
    const name = (event.event || "").toLowerCase();
    if (agent === "system" || name.startsWith("workflow.")) return false;
    const status = (event.status || "").toUpperCase();
    return (
      status === "FAILED" ||
      status === "FAIL" ||
      name.includes("failed") ||
      name.includes("timed_out") ||
      name.includes("interrupted")
    );
  });
  if (!failed) return null;
  const agent = (failed.agent || "").toLowerCase();
  const name = (failed.event || "").toLowerCase();
  if (agent === "planner" || name.includes("planner")) return 2;
  if (agent === "memory") return 1;
  if (agent === "coder" || name.includes("coder")) return 4;
  if (agent === "tester") return 5;
  if (agent === "reviewer") return 6;
  if (name.includes("preview")) return 8;
  if (agent === "evaluation" || name.includes("evaluation")) return 7;
  return null;
}

export function stageMarks(phase?: string | null, status?: string | null, events: ProgressEvent[] = []): StageMark[] {
  const current = normalizeRunPhase(phase, status);
  if (current === "FAILED" || current === "TIMED_OUT" || current === "INTERRUPTED" || (status || "").toLowerCase() === "failed" || (status || "").toLowerCase() === "timed_out") {
    let failedAt = failureStageIndex(events);
    if (failedAt == null) {
      if (current.includes("EVAL")) failedAt = 7;
      else if (current.includes("REVIEW")) failedAt = 6;
      else if (current.includes("TEST")) failedAt = 5;
      else if (current.includes("COD") || current === "REEXECUTING") failedAt = 4;
      else if (current.includes("PLAN") || current.includes("APPROVAL")) failedAt = 2;
    }
    return PROGRESS_STAGES.map((_, index) => {
      if (failedAt == null) return index === 0 ? "failed" : "pending";
      if (index < failedAt) return "complete";
      if (index === failedAt) return "failed";
      return "pending";
    });
  }
  const position = PHASE_POSITION[current];
  if (!position) {
    return PROGRESS_STAGES.map((_, index) => (index === 0 && current !== "IDLE" && current !== "CANCELLED" ? "active" : "pending"));
  }
  return PROGRESS_STAGES.map((_, index) => {
    if (index < position.index) return "complete";
    if (index === position.index) return position.done ? "complete" : "active";
    return "pending";
  });
}

function stageMessage(phase: string, retrying: boolean): string {
  if (phase === "CANCELLING") return MESSAGES.cancelling;
  if (phase === "CANCELLED") return MESSAGES.cancelled;
  if (phase === "TIMED_OUT") return MESSAGES.timedOut;
  if (phase === "INTERRUPTED") return MESSAGES.interrupted;
  if (retrying) return MESSAGES.retry;
  if (phase === "FAILED") return MESSAGES.failed;
  if (phase === "COMPLETED" || phase === "PREVIEW_RUNNING") return MESSAGES.done;
  if (phase === "RECEIVED" || phase === "IDLE") return MESSAGES.queued;
  if (phase === "MEMORY_RETRIEVED") return MESSAGES.memory;
  if (phase === "PLANNING") return MESSAGES.plan;
  if (phase === "AWAITING_PLAN_APPROVAL" || phase === "PLAN_APPROVED") return MESSAGES.approval;
  if (phase === "CODING" || phase === "CODE_GENERATED" || phase === "REEXECUTING") return MESSAGES.code;
  if (phase === "TESTING" || phase === "TESTED") return MESSAGES.test;
  if (phase === "REVIEWING" || phase === "REVIEWED") return MESSAGES.review;
  if (phase === "EVALUATING" || phase === "EVALUATION_FAILED" || phase === "EVALUATION_PASSED" || phase === "FEEDBACK_GENERATED") return MESSAGES.evaluation;
  if (phase === "STARTING_PREVIEW") return MESSAGES.preview;
  return MESSAGES.queued;
}

export function progressFraction(marks: StageMark[]): number {
  if (marks.length === 0) return 0;
  const score = marks.reduce((sum, mark) => sum + (mark === "complete" ? 1 : mark === "active" || mark === "failed" ? 0.45 : 0), 0);
  return Math.max(0, Math.min(1, score / marks.length));
}

export function isRetrying(phase?: string | null, status?: string | null, events: ProgressEvent[] = [], iteration = 0): boolean {
  void status;
  void events;
  void iteration;
  return (phase || "").toUpperCase() === "REEXECUTING";
}

function quotaMessage(text: string): string | null {
  const lowered = text.toLowerCase();
  if (lowered.includes("free-model") || lowered.includes("free-models-per-day")) {
    return "The OpenRouter free-model daily limit is exhausted. Add credits or wait for the limit to reset. Real mode was not simulated.";
  }
  if (lowered.includes("enough credits") || lowered.includes("insufficient credits") || lowered.includes("paid model was not selected")) {
    return "The provider account does not have enough credits. A paid model was not selected. Real mode was not simulated.";
  }
  return null;
}

export function progressView(input: {
  phase?: string | null;
  status?: string | null;
  events?: ProgressEvent[];
  elapsedSeconds?: number;
  iteration?: number;
  error?: string | null;
  diagnostic?: string | null;
}) {
  const events = input.events || [];
  const phase = normalizeRunPhase(input.phase, input.status);
  const marks = stageMarks(input.phase, input.status, events);
  const activeIndex = marks.findIndex((mark) => mark === "active" || mark === "failed");
  const index = activeIndex >= 0 ? activeIndex : Math.max(0, marks.lastIndexOf("complete"));
  const blocked = quotaMessage(`${input.error || ""} ${input.diagnostic || ""}`);
  const retrying = !blocked && isRetrying(input.phase, input.status, events, input.iteration || 0) && marks[index] === "active";
  const message = blocked || stageMessage(phase, retrying);
  const latest = [...events].reverse().find((event) => {
    const name = event.event || "";
    if (!name) return false;
    const terminal = isTerminalRun(input.status, input.phase);
    const premature = name === "workflow_completed" || name === "workflow.completed";
    if (premature && !terminal) return false;
    const staleFailure = name === "workflow.failed" || name === "workflow_failed";
    if (staleFailure && !terminal) return false;
    return true;
  });
  return {
    stages: PROGRESS_STAGES,
    marks,
    stage: PROGRESS_STAGES[index],
    agent: STAGE_AGENT[index],
    message,
    activity: latest?.event || "",
    retrying,
    terminal: isTerminalRun(input.status, input.phase),
  };
}
