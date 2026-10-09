"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { WorkflowRun } from "@/types";
import { Badge, Card } from "@/components/ui/card";

function duration(run: WorkflowRun): string {
  if (!run.started_at || !run.completed_at) return "—";
  const ms = new Date(run.completed_at).getTime() - new Date(run.started_at).getTime();
  if (Number.isNaN(ms) || ms < 0) return "—";
  return `${Math.round(ms / 1000)}s`;
}

export default function RunsPage() {
  const [runs, setRuns] = useState<WorkflowRun[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.workflow.list().then(setRuns).catch((e) => setError(e.message));
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <p className="text-[11px] uppercase tracking-[0.18em] text-muted-foreground">Workflow</p>
        <h1 className="mt-1 font-serif text-3xl tracking-tight">Runs</h1>
        <p className="mt-2 max-w-3xl text-xs leading-5 text-muted-foreground">
          RECEIVED · MEMORY_RETRIEVED · PLANNING · AWAITING_PLAN_APPROVAL · PLAN_APPROVED · CODING · CODE_GENERATED · TESTING · TESTED · REVIEWING · REVIEWED · EVALUATING · EVALUATION_FAILED · FEEDBACK_GENERATED · REEXECUTING · EVALUATION_PASSED · STARTING_PREVIEW · PREVIEW_RUNNING · COMPLETED · FAILED · CANCELLED
        </p>
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
      {runs && runs.length === 0 && <p className="text-sm text-muted-foreground">No runs yet.</p>}
      <div className="max-w-full overflow-x-auto rounded-xl border border-border">
        <table className="w-full text-left text-sm">
          <thead className="bg-muted/60 text-xs uppercase text-muted-foreground">
            <tr>
              <th className="px-4 py-3">Run</th>
              <th className="px-4 py-3">Project</th>
              <th className="px-4 py-3">When</th>
              <th className="px-4 py-3">Duration</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">Iterations</th>
              <th className="px-4 py-3">Phase</th>
              <th className="px-4 py-3">Mode</th>
            </tr>
          </thead>
          <tbody>
            {runs?.map((r) => (
              <tr key={r.id} className="border-t border-border">
                <td className="px-4 py-3 font-mono text-xs">
                  <Link className="underline" href={`/runs/${r.id}`}>
                    {r.id.slice(0, 8)}
                  </Link>
                </td>
                <td className="px-4 py-3 font-mono text-xs">{r.project_id.slice(0, 8)}</td>
                <td className="px-4 py-3">{new Date(r.created_at).toLocaleString()}</td>
                <td className="px-4 py-3">{duration(r)}</td>
                <td className="px-4 py-3">
                  <Badge tone={r.status === "failed" ? "bad" : r.status === "completed" ? "ok" : "warn"}>{r.status}</Badge>
                </td>
                <td className="px-4 py-3">
                  {r.iteration_count}/{r.max_iterations}
                </td>
                <td className="px-4 py-3 font-mono text-xs">{r.phase || "—"}</td>
                <td className="px-4 py-3">{r.demo_mode ? <Badge tone="demo">DEMO</Badge> : <Badge tone="ok">REAL</Badge>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
