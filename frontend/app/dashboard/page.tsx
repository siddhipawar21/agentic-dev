"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { Health } from "@/types";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/card";
import { useActiveRun } from "@/components/active-run-provider";
import { agentPipelineStates } from "@/lib/workflow-visual";

const PIPELINE = ["planner", "coder", "tester", "reviewer", "evaluation"] as const;

export default function DashboardPage() {
  const [health, setHealth] = useState<Health | null>(null);
  const { run, project, evals, loading } = useActiveRun();
  const pipeline = agentPipelineStates(run?.phase, run?.status);
  const latestEval = evals.at(-1);

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
  }, []);

  return (
    <div className="space-y-10">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] uppercase tracking-[0.18em] text-muted-foreground">Aegis Forge</p>
          <h1 className="mt-1 font-serif text-3xl tracking-tight">Dashboard</h1>
        </div>
        <Button asChild>
          <Link href="/projects/new">Start development</Link>
        </Button>
      </div>

      <section className="grid gap-8 md:grid-cols-2">
        <div>
          <p className="text-[11px] uppercase tracking-[0.16em] text-muted-foreground">Active project</p>
          <p className="mt-2 font-serif text-2xl">{project?.name || "No active project"}</p>
          <p className="mt-2 text-sm text-muted-foreground">{project?.description || "Start a development request to create one."}</p>
        </div>
        <div>
          <p className="text-[11px] uppercase tracking-[0.16em] text-muted-foreground">Current run</p>
          {run ? (
            <>
              <p className="mt-2 font-mono text-sm">{run.id.slice(0, 8)}</p>
              <p className="mt-1 text-sm">{run.phase || run.status}</p>
              <p className="text-xs text-muted-foreground">
                Iteration {run.iteration_count}/{run.max_iterations}
              </p>
              <Button asChild size="sm" variant="outline" className="mt-3">
                <Link href={`/runs/${run.id}`}>Open command center</Link>
              </Button>
            </>
          ) : (
            <p className="mt-2 text-sm text-muted-foreground">{loading ? "Loading…" : "No active run"}</p>
          )}
        </div>
      </section>

      <section>
        <p className="text-[11px] uppercase tracking-[0.16em] text-muted-foreground">Agent pipeline</p>
        <ul className="mt-4 divide-y divide-border/70">
          {PIPELINE.map((id) => (
            <li key={id} className="flex items-center justify-between py-3">
              <span className="capitalize">{id}</span>
              <Badge
                tone={
                  pipeline[id] === "COMPLETED"
                    ? "ok"
                    : pipeline[id] === "FAILED"
                      ? "bad"
                      : pipeline[id] === "RUNNING"
                        ? "warn"
                        : "neutral"
                }
              >
                {pipeline[id]}
              </Badge>
            </li>
          ))}
        </ul>
      </section>

      <section className="grid gap-6 text-sm md:grid-cols-2">
        <div>
          <p className="text-[11px] uppercase tracking-[0.16em] text-muted-foreground">Evaluation</p>
          <p className="mt-2">
            {latestEval ? (
              <Badge tone={latestEval.status === "PASS" ? "ok" : "bad"}>{latestEval.status}</Badge>
            ) : (
              <span className="text-muted-foreground">No evaluation available yet.</span>
            )}
          </p>
        </div>
        <div>
          <p className="text-[11px] uppercase tracking-[0.16em] text-muted-foreground">Preview</p>
          <p className="mt-2 text-muted-foreground">{run?.phase || "Idle"}</p>
        </div>
      </section>
      {health && (
        <p className="text-xs text-muted-foreground">
          {health.llm_configured ? "Live LLM" : health.llm_message} · isolation {health.isolation_mode || "unspecified"}
        </p>
      )}
    </div>
  );
}
