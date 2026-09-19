"use client";

import { Badge, Card } from "@/components/ui/card";
import type { StreamEvent } from "@/types";

const AGENTS = ["planner", "coder", "tester", "reviewer"] as const;

function statusFor(agent: string, events: StreamEvent[]): string {
  const relevant = events.filter((e) => e.agent === agent);
  if (!relevant.length) return "IDLE";
  const last = relevant[relevant.length - 1];
  if (last.status === "RUNNING") return "RUNNING";
  if (last.status === "FAILED" || last.status === "FAIL") return "FAILED";
  if (last.status === "COMPLETED" || last.status === "PASS") return "COMPLETED";
  if (last.status === "WAITING") return "WAITING";
  return last.status || "IDLE";
}

export function AgentCards({ events, outputs }: { events: StreamEvent[]; outputs: Record<string, unknown> }) {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      {AGENTS.map((agent) => {
        const st = statusFor(agent, events);
        const started = events.find((e) => e.agent === agent && e.event.includes("started"));
        const completed = events.find((e) => e.agent === agent && (e.event.includes("completed") || e.event === "test_completed" || e.event === "review_completed"));
        const err = events.find((e) => e.agent === agent && (e.status === "FAILED" || e.event.includes("failed")));
        const out = outputs[agent];
        return (
          <Card key={agent} className={st === "RUNNING" ? "ring-1 ring-accent" : ""}>
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-semibold uppercase tracking-wide">{agent}</h3>
              <Badge tone={st === "FAILED" ? "bad" : st === "COMPLETED" ? "ok" : st === "RUNNING" ? "warn" : "neutral"}>{st}</Badge>
            </div>
            <p className="text-xs text-muted-foreground">Current: {events.filter((e) => e.agent === agent).at(-1)?.event || "idle"}</p>
            <p className="mt-1 text-xs text-muted-foreground">Started: {started?.timestamp ? new Date(started.timestamp).toLocaleTimeString() : "—"}</p>
            <p className="text-xs text-muted-foreground">Completed: {completed?.timestamp ? new Date(completed.timestamp).toLocaleTimeString() : "—"}</p>
            {err && <p className="mt-2 text-xs text-destructive">{String((err.payload as { error?: string } | undefined)?.error || "Agent reported a failure.")}</p>}
            <details className="mt-3">
              <summary className="cursor-pointer text-xs font-medium">Expand output</summary>
              <pre className="mt-2 max-h-48 overflow-auto rounded-lg bg-muted p-2 font-mono text-[11px]">
                {out ? JSON.stringify(out, null, 2) : "No output stored yet."}
              </pre>
            </details>
          </Card>
        );
      })}
    </div>
  );
}
