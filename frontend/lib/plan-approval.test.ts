import assert from "node:assert/strict";
import { planPollFailure, planPollOutcome } from "./plan-approval";

assert.equal(planPollOutcome({ status: "running", phase: "PLANNING" }), "pending");
assert.equal(planPollOutcome({ status: "awaiting_plan_approval", phase: "AWAITING_PLAN_APPROVAL" }), "ready");
assert.equal(planPollOutcome({ status: "running", phase: "AWAITING_PLAN_APPROVAL" }), "ready");

const failed = {
  status: "failed",
  phase: "FAILED",
  error_message: "Planner failed: the model provider is not configured.",
};
assert.equal(planPollOutcome(failed), "failed");
assert.equal(planPollFailure(failed), "Planner failed: the model provider is not configured.");

const timedOut = {
  status: "timed_out",
  latest_diagnostic: "The planner stage exceeded its deadline.",
};
assert.equal(planPollOutcome(timedOut), "failed");
assert.match(planPollFailure(timedOut), /deadline/);

assert.equal(planPollOutcome({ status: "cancelled" }), "failed");
assert.equal(planPollOutcome({ status: "interrupted" }), "failed");
assert.match(planPollFailure({ status: "failed" }), /failed before a plan was ready/);

console.log("plan-approval tests passed");
