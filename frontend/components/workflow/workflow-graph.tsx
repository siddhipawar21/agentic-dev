"use client";

import { cn } from "@/lib/utils";
import type { StreamEvent } from "@/types";

const NODES = [
  "User",
  "FastAPI",
  "LangGraph",
  "Memory",
  "Planner",
  "Coder",
  "Tester",
  "Reviewer",
  "Evaluation",
  "Feedback",
  "Final Output",
];

function activeFromEvents(events: StreamEvent[]): string {
  const last = [...events].reverse().find((e) => e.event && e.event !== "ping");
  if (!last) return "";
  const map: Record<string, string> = {
    workflow_started: "FastAPI",
    "workflow.started": "FastAPI",
    memory_retrieved: "Memory",
    "memory.retrieved": "Memory",
    planner_started: "Planner",
    "planner.started": "Planner",
    planner_completed: "Planner",
    "planner.completed": "Planner",
    "plan.awaiting_approval": "Planner",
    "plan.approved": "Planner",
    coder_started: "Coder",
    "coder.started": "Coder",
    file_created: "Coder",
    "files.created": "Coder",
    coder_completed: "Coder",
    "coder.completed": "Coder",
    tester_started: "Tester",
    "tester.started": "Tester",
    test_completed: "Tester",
    "test.completed": "Tester",
    review_started: "Reviewer",
    "reviewer.started": "Reviewer",
    review_completed: "Reviewer",
    "reviewer.completed": "Reviewer",
    evaluation_started: "Evaluation",
    "evaluation.started": "Evaluation",
    evaluation_completed: "Evaluation",
    "evaluation.passed": "Evaluation",
    "evaluation.failed": "Evaluation",
    feedback_generated: "Feedback",
    "feedback.created": "Feedback",
    reexecution_started: "LangGraph",
    "reexecution.started": "LangGraph",
    workflow_completed: "Final Output",
    "workflow.completed": "Final Output",
  };
  return map[last.event] || "LangGraph";
}

export function WorkflowGraph({ events }: { events: StreamEvent[] }) {
  const active = activeFromEvents(events);
  return (
    <div className="surface p-4">
      <h3 className="mb-4 text-sm font-semibold">Live workflow graph</h3>
      <div className="flex flex-wrap items-center gap-2">
        {NODES.map((n, i) => (
          <div key={n} className="flex items-center gap-2">
            <div
              className={cn(
                "rounded-xl border px-3 py-2 text-xs font-medium",
                active === n ? "border-foreground/40 bg-muted text-foreground" : "border-border text-muted-foreground",
              )}
            >
              {n}
            </div>
            {i < NODES.length - 1 && (
              <span className={cn("h-px w-6 bg-border", active === n && "bg-foreground/40")} aria-hidden />
            )}
          </div>
        ))}
      </div>
      <p className="mt-3 text-xs text-muted-foreground">
        Edges highlight from live backend events. Evaluation FAIL routes back through feedback → orchestrator.
      </p>
    </div>
  );
}
