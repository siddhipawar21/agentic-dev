export const SHELF_VOLUMES = [
  { index: 0, id: "planner", title: "Planner", purpose: "Transforms natural-language requirements into a structured implementation plan." },
  { index: 1, id: "coder", title: "Coder", purpose: "Generates the actual project files from the approved plan." },
  { index: 2, id: "tester", title: "Tester", purpose: "Runs real automated tests against generated software." },
  { index: 3, id: "reviewer", title: "Reviewer", purpose: "Reviews generated code, architecture, and test results." },
  { index: 4, id: "evaluation", title: "Evaluation", purpose: "Determines whether the application satisfies the original request." },
  { index: 5, id: "memory", title: "Memory", purpose: "SQLite episodic memory and ChromaDB semantic memory." },
  { index: 6, id: "preview", title: "Preview", purpose: "The generated application running in a controlled environment." },
] as const;

export type AgentVisualState = "IDLE" | "WAITING" | "RUNNING" | "COMPLETED" | "FAILED" | "BLOCKED";

const PREVIEW_PHASES = new Set(["STARTING_PREVIEW", "PREVIEW_RUNNING", "COMPLETED"]);
const PREVIEW_BLOCKED = new Set([
  "RECEIVED",
  "MEMORY_RETRIEVED",
  "PLANNING",
  "AWAITING_PLAN_APPROVAL",
  "PLAN_APPROVED",
  "CODING",
  "CODE_GENERATED",
  "TESTING",
  "TESTED",
  "REVIEWING",
  "REVIEWED",
  "EVALUATING",
  "EVALUATION_FAILED",
  "FEEDBACK_GENERATED",
  "REEXECUTING",
]);

export function normalizePhase(phase?: string | null, status?: string | null): string {
  const p = (phase || "").toUpperCase();
  if (p) return p;
  const s = (status || "").toLowerCase();
  if (s === "awaiting_plan_approval") return "AWAITING_PLAN_APPROVAL";
  if (s === "completed") return "COMPLETED";
  if (s === "failed") return "FAILED";
  if (s === "cancelled") return "CANCELLED";
  if (s === "queued") return "RECEIVED";
  return "IDLE";
}

export function volumeIndexForPhase(phase?: string | null, status?: string | null): number {
  const p = normalizePhase(phase, status);
  if (p === "MEMORY_RETRIEVED") return 5;
  if (p === "CODING" || p === "CODE_GENERATED" || p === "REEXECUTING") return 1;
  if (p === "TESTING" || p === "TESTED") return 2;
  if (p === "REVIEWING" || p === "REVIEWED") return 3;
  if (
    p === "EVALUATING" ||
    p === "EVALUATION_FAILED" ||
    p === "EVALUATION_PASSED" ||
    p === "FEEDBACK_GENERATED"
  )
    return 4;
  if (p === "STARTING_PREVIEW" || p === "PREVIEW_RUNNING" || p === "COMPLETED") return 6;
  if (p === "FAILED" || p === "CANCELLED") return 0;
  return 0;
}

export function previewIsReady(phase?: string | null, status?: string | null): boolean {
  return PREVIEW_PHASES.has(normalizePhase(phase, status));
}

export function previewIsStarting(phase?: string | null, status?: string | null): boolean {
  return normalizePhase(phase, status) === "STARTING_PREVIEW";
}

export function previewIsBlocked(phase?: string | null, status?: string | null): boolean {
  const p = normalizePhase(phase, status);
  if (p === "IDLE") return true;
  return PREVIEW_BLOCKED.has(p) || p === "FAILED" || p === "CANCELLED";
}

export function previewUnavailableCopy(phase?: string | null, status?: string | null): string {
  const p = normalizePhase(phase, status);
  if (p === "AWAITING_PLAN_APPROVAL" || p === "PLANNING" || p === "RECEIVED") {
    return "Preview unavailable until the plan is approved and the application is generated.";
  }
  if (p === "CODING" || p === "CODE_GENERATED" || p === "TESTING" || p === "TESTED" || p === "REVIEWING" || p === "REVIEWED" || p === "EVALUATING") {
    return "Preview will become available after the application passes evaluation.";
  }
  if (p === "EVALUATION_FAILED" || p === "FEEDBACK_GENERATED" || p === "REEXECUTING") {
    return "Preview is withheld because evaluation has not passed. Feedback is driving re-execution.";
  }
  if (p === "STARTING_PREVIEW") return "Starting application…";
  if (p === "FAILED") return "This run failed before a healthy preview could start.";
  return "Preview will become available after the application passes evaluation.";
}

export function agentPipelineStates(
  phase?: string | null,
  status?: string | null,
): Record<"planner" | "coder" | "tester" | "reviewer" | "evaluation", AgentVisualState> {
  const p = normalizePhase(phase, status);
  const waiting = "WAITING" as const;
  const idle = "IDLE" as const;
  const running = "RUNNING" as const;
  const done = "COMPLETED" as const;
  const failed = "FAILED" as const;
  const blocked = "BLOCKED" as const;

  const base = {
    planner: idle,
    coder: idle,
    tester: idle,
    reviewer: idle,
    evaluation: idle,
  };

  if (p === "IDLE") return base;
  if (p === "FAILED") {
    return { planner: done, coder: waiting, tester: waiting, reviewer: waiting, evaluation: failed };
  }

  const order: Array<typeof p> = [
    "RECEIVED",
    "MEMORY_RETRIEVED",
    "PLANNING",
    "AWAITING_PLAN_APPROVAL",
    "PLAN_APPROVED",
    "CODING",
    "CODE_GENERATED",
    "TESTING",
    "TESTED",
    "REVIEWING",
    "REVIEWED",
    "EVALUATING",
    "EVALUATION_FAILED",
    "FEEDBACK_GENERATED",
    "REEXECUTING",
    "EVALUATION_PASSED",
    "STARTING_PREVIEW",
    "PREVIEW_RUNNING",
    "COMPLETED",
  ];

  const idx = order.indexOf(p as (typeof order)[number]);

  let planner: AgentVisualState = waiting;
  let coder: AgentVisualState = waiting;
  let tester: AgentVisualState = waiting;
  let reviewer: AgentVisualState = waiting;
  let evaluation: AgentVisualState = waiting;

  if (p === "PLANNING" || p === "RECEIVED" || p === "MEMORY_RETRIEVED") planner = running;
  else if (idx >= order.indexOf("AWAITING_PLAN_APPROVAL")) planner = done;

  if (p === "AWAITING_PLAN_APPROVAL") {
    coder = blocked;
  }

  if (p === "CODING" || p === "REEXECUTING") coder = running;
  else if (idx >= order.indexOf("CODE_GENERATED")) coder = done;

  if (p === "TESTING") tester = running;
  else if (idx >= order.indexOf("TESTED")) tester = done;
  else if (planner === done && coder !== done && p !== "AWAITING_PLAN_APPROVAL") tester = waiting;

  if (p === "REVIEWING") reviewer = running;
  else if (idx >= order.indexOf("REVIEWED")) reviewer = done;

  if (p === "EVALUATING") evaluation = running;
  else if (p === "EVALUATION_FAILED") evaluation = failed;
  else if (idx >= order.indexOf("EVALUATION_PASSED")) evaluation = done;

  if (p === "COMPLETED" || p === "PREVIEW_RUNNING" || p === "STARTING_PREVIEW") {
    planner = done;
    coder = done;
    tester = done;
    reviewer = done;
    evaluation = done;
  }

  return { planner, coder, tester, reviewer, evaluation };
}

export function isAwaitingPlanApproval(phase?: string | null, status?: string | null): boolean {
  return normalizePhase(phase, status) === "AWAITING_PLAN_APPROVAL" || status === "awaiting_plan_approval";
}

export function filesExpected(phase?: string | null, status?: string | null): boolean {
  const p = normalizePhase(phase, status);
  return [
    "CODING",
    "CODE_GENERATED",
    "TESTING",
    "TESTED",
    "REVIEWING",
    "REVIEWED",
    "EVALUATING",
    "EVALUATION_FAILED",
    "EVALUATION_PASSED",
    "FEEDBACK_GENERATED",
    "REEXECUTING",
    "STARTING_PREVIEW",
    "PREVIEW_RUNNING",
    "COMPLETED",
  ].includes(p);
}

export function friendlyFilesError(message: string, phase?: string | null, status?: string | null): string {
  if (!message.toLowerCase().includes("no generated files")) return message;
  if (!filesExpected(phase, status)) {
    return "No generated files yet. Files appear after the plan is approved and the Coder writes the workspace.";
  }
  return message;
}
