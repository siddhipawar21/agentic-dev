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
  if (s === "timed_out") return "TIMED_OUT";
  if (s === "interrupted") return "INTERRUPTED";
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
  events: { agent?: string; event?: string; status?: string }[] = [],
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
  const statusLower = (status || "").toLowerCase();
  if (
    p === "FAILED" ||
    p === "TIMED_OUT" ||
    p === "INTERRUPTED" ||
    statusLower === "failed" ||
    statusLower === "timed_out" ||
    statusLower === "interrupted"
  ) {
    const names = ["planner", "coder", "tester", "reviewer", "evaluation"] as const;
    const failedEvent = [...events].reverse().find((event) => {
      const agentName = (event.agent || "").toLowerCase();
      if (!names.includes(agentName as (typeof names)[number])) return false;
      const statusName = (event.status || "").toUpperCase();
      const label = (event.event || "").toLowerCase();
      return (
        statusName === "FAILED" ||
        statusName === "FAIL" ||
        label.includes("failed") ||
        label.includes("timed_out") ||
        label.includes("interrupted")
      );
    });
    let agent = (failedEvent?.agent || "").toLowerCase();
    let failedAt = names.indexOf(agent as (typeof names)[number]);
    if (failedAt < 0) {
      const anyFailed = [...events].reverse().find((event) => {
        const label = (event.event || "").toLowerCase();
        const statusName = (event.status || "").toUpperCase();
        return (
          statusName === "FAILED" ||
          statusName === "FAIL" ||
          label.includes("failed") ||
          label.includes("timed_out") ||
          label.includes("interrupted")
        );
      });
      const lbl = (anyFailed?.event || "").toLowerCase();
      if (lbl.includes("eval")) failedAt = 4;
      else if (lbl.includes("review")) failedAt = 3;
      else if (lbl.includes("test")) failedAt = 2;
      else if (lbl.includes("coder") || lbl.includes("coding") || lbl.includes("file")) failedAt = 1;
      else if (lbl.includes("plan")) failedAt = 0;
    }
    if (failedAt < 0) {
      if (p.includes("EVAL")) failedAt = 4;
      else if (p.includes("REVIEW")) failedAt = 3;
      else if (p.includes("TEST")) failedAt = 2;
      else if (p.includes("COD")) failedAt = 1;
      else if (p.includes("PLAN")) failedAt = 0;
    }
    if (failedAt < 0) {
      const lastActive = [...events].reverse().find((event) => {
        const a = (event.agent || "").toLowerCase();
        return names.includes(a as (typeof names)[number]);
      });
      if (lastActive?.agent) {
        failedAt = names.indexOf(lastActive.agent.toLowerCase() as (typeof names)[number]);
      }
    }
    if (failedAt < 0) {
      failedAt = 0;
    }
    return {
      planner: failedAt === 0 ? failed : done,
      coder: failedAt === 1 ? failed : failedAt > 1 ? done : waiting,
      tester: failedAt === 2 ? failed : failedAt > 2 ? done : waiting,
      reviewer: failedAt === 3 ? failed : failedAt > 3 ? done : waiting,
      evaluation: failedAt === 4 ? failed : waiting,
    };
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

  if (p === "REEXECUTING") {
    return { planner: done, coder: running, tester: waiting, reviewer: waiting, evaluation: waiting };
  }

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

  const reviewerRan = events.some((event) => {
    const agent = (event.agent || "").toLowerCase();
    const name = (event.event || "").toLowerCase();
    return agent === "reviewer" || name.startsWith("review");
  });
  if ((p === "EVALUATING" || p === "EVALUATION_FAILED" || p === "FEEDBACK_GENERATED") && !reviewerRan) {
    reviewer = waiting;
  }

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
