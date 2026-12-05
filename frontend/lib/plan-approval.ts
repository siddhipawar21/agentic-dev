export type PlanPoll = {
  status?: string;
  phase?: string | null;
  error_message?: string;
  latest_diagnostic?: string;
};

const TERMINAL = new Set(["failed", "cancelled", "timed_out", "interrupted"]);

export function planPollOutcome(poll: PlanPoll): "ready" | "failed" | "pending" {
  const status = poll.status || "";
  if (status === "awaiting_plan_approval" || poll.phase === "AWAITING_PLAN_APPROVAL") return "ready";
  if (TERMINAL.has(status)) return "failed";
  return "pending";
}

export function planPollFailure(poll: PlanPoll): string {
  const detail = (poll.error_message || poll.latest_diagnostic || "").trim();
  if (detail) return detail;
  return `Run ${poll.status || "stopped"} before a plan was ready`;
}
