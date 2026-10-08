"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { Health, Stats } from "@/types";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/card";
import { useActiveRun } from "@/components/active-run-provider";
import { agentPipelineStates, SHELF_VOLUMES } from "@/lib/workflow-visual";

export default function DashboardPage() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { run, project, evals, memory } = useActiveRun();
  const pipeline = agentPipelineStates(run?.phase, run?.status);
  const latestEval = evals.at(-1);

  useEffect(() => {
    Promise.all([api.stats(), api.health()])
      .then(([s, h]) => {
        setStats(s);
        setHealth(h);
      })
      .catch((e) => setError(e.message));
  }, []);

  return (
    <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)_280px]">
      <aside className="order-2 space-y-3 lg:order-1">
        <div className="panel-glass p-4">
          <p className="text-[11px] uppercase tracking-[0.16em] text-muted-foreground">Active project</p>
          <h2 className="mt-1 font-serif text-2xl">{project?.name || "None yet"}</h2>
          <p className="mt-2 text-xs leading-5 text-muted-foreground">
            {project?.description || "Start a development request to open a project."}
          </p>
        </div>
        <div className="panel-glass p-4">
          <p className="text-[11px] uppercase tracking-[0.16em] text-muted-foreground">Current run</p>
          {run ? (
            <>
              <p className="mt-1 font-mono text-xs">{run.id.slice(0, 8)}</p>
              <p className="mt-2 text-sm">{run.phase || run.status}</p>
              <p className="text-xs text-muted-foreground">
                Iteration {run.iteration_count}/{run.max_iterations}
              </p>
              <Button asChild size="sm" className="mt-3">
                <Link href={`/runs/${run.id}`}>Open command center</Link>
              </Button>
            </>
          ) : (
            <p className="mt-2 text-sm text-muted-foreground">No runs stored.</p>
          )}
        </div>
        <div className="flex gap-2">
          <Button asChild>
            <Link href="/projects/new">New run</Link>
          </Button>
          <Button asChild variant="outline">
            <Link href="/projects/new">Student API</Link>
          </Button>
        </div>
      </aside>

      <section className="order-1 min-h-[42vh] lg:order-2">
        <div className="pointer-events-none hidden h-[48vh] lg:block" aria-hidden />
        <div className="panel-glass p-4">
          <p className="text-[11px] uppercase tracking-[0.16em] text-[#c87046]">Agent pipeline</p>
          <ol className="mt-3 grid gap-2 sm:grid-cols-2">
            {SHELF_VOLUMES.slice(0, 5).map((v) => {
              const state = pipeline[v.id as keyof typeof pipeline];
              return (
                <li key={v.id} className="rounded-md border border-border/50 px-3 py-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-serif">{v.title}</span>
                    <Badge tone={state === "COMPLETED" ? "ok" : state === "FAILED" ? "bad" : state === "RUNNING" ? "warn" : "neutral"}>
                      {state}
                    </Badge>
                  </div>
                </li>
              );
            })}
          </ol>
        </div>
      </section>

      <aside className="order-3 space-y-3">
        <div className="panel-glass p-4">
          <p className="text-[11px] uppercase tracking-[0.16em] text-muted-foreground">Memory</p>
          <p className="mt-2 text-sm">
            SQLite: {memory.episodic === null ? "—" : `${memory.episodic} episodic events`}
          </p>
          <p className="text-sm">
            ChromaDB: {memory.semantic === null ? "—" : `${memory.semantic} semantic matches`}
          </p>
          <p className="mt-2 text-[11px] text-muted-foreground">Values load from the backend. Empty means none stored.</p>
        </div>
        <div className="panel-glass p-4">
          <p className="text-[11px] uppercase tracking-[0.16em] text-muted-foreground">Evaluation</p>
          {latestEval ? (
            <>
              <Badge tone={latestEval.status === "PASS" ? "ok" : "bad"}>{latestEval.status}</Badge>
              <p className="mt-2 text-sm">Score: {latestEval.score === null ? "Not measured" : latestEval.score}</p>
            </>
          ) : (
            <p className="mt-2 text-sm text-muted-foreground">No evaluation stored yet.</p>
          )}
        </div>
        <div className="panel-glass p-4">
          <p className="text-[11px] uppercase tracking-[0.16em] text-muted-foreground">Preview</p>
          <p className="mt-2 text-sm">{run?.phase || "Idle"}</p>
        </div>
        {health && (
          <p className="text-xs text-muted-foreground">
            {health.demo_mode ? "Demo mode" : "Live LLM"} · {health.llm_message}
          </p>
        )}
        {error && <p className="text-sm text-destructive">{error}</p>}
        {stats && (
          <p className="text-[11px] text-muted-foreground">
            {stats.projects} projects · {stats.active_runs} active · {stats.memory_entries} memory entries
          </p>
        )}
      </aside>
    </div>
  );
}
