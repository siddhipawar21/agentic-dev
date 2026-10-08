"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Badge } from "@/components/ui/card";
import { api } from "@/lib/api";
import { useActiveRun } from "@/components/active-run-provider";
import { agentPipelineStates } from "@/lib/workflow-visual";

const AGENTS = [
  {
    slug: "planner" as const,
    title: "Planner",
    role: "Transforms software requirements into a structured implementation plan.",
  },
  {
    slug: "coder" as const,
    title: "Coder",
    role: "Generates the actual project files from the approved plan.",
  },
  {
    slug: "tester" as const,
    title: "Tester",
    role: "Runs real automated tests against generated software.",
  },
  {
    slug: "reviewer" as const,
    title: "Reviewer",
    role: "Reviews generated code, architecture, and test results.",
  },
];

export default function AgentsPage() {
  const [stats, setStats] = useState<Record<string, Record<string, unknown>> | null>(null);
  const { run, evals } = useActiveRun();
  const pipeline = agentPipelineStates(run?.phase, run?.status);
  const latestEval = evals.at(-1);

  useEffect(() => {
    api.agents.stats().then(setStats).catch(() => setStats(null));
  }, []);

  return (
    <div className="space-y-8">
      <div>
        <p className="text-[11px] uppercase tracking-[0.18em] text-muted-foreground">Observability</p>
        <h1 className="mt-1 font-serif text-3xl tracking-tight">Agents</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          {run ? `Current run ${run.id.slice(0, 8)} · ${run.phase || run.status}` : "No execution yet."}
        </p>
      </div>

      <ul className="divide-y divide-border/70">
        {AGENTS.map((a) => {
          const live = stats?.[a.slug] || {};
          const state = pipeline[a.slug];
          const last = live.latest_status ?? live.last_status ?? live.last_result;
          return (
            <li key={a.slug} className="py-6">
              <div className="flex flex-wrap items-baseline justify-between gap-3">
                <Link href={`/agents/${a.slug}`} className="font-serif text-2xl hover:text-[#c87046]">
                  {a.title}
                </Link>
                <Badge tone={state === "COMPLETED" ? "ok" : state === "FAILED" ? "bad" : state === "RUNNING" ? "warn" : "neutral"}>
                  {state}
                </Badge>
              </div>
              <p className="mt-2 max-w-2xl text-sm leading-6 text-muted-foreground">{a.role}</p>
              <dl className="mt-4 grid gap-3 text-xs sm:grid-cols-3">
                <div>
                  <dt className="uppercase tracking-[0.14em] text-muted-foreground">Latest run</dt>
                  <dd className="mt-1">{run ? run.id.slice(0, 8) : "No execution yet"}</dd>
                </div>
                <div>
                  <dt className="uppercase tracking-[0.14em] text-muted-foreground">Iteration</dt>
                  <dd className="mt-1">{run ? `${run.iteration_count}/${run.max_iterations}` : "—"}</dd>
                </div>
                <div>
                  <dt className="uppercase tracking-[0.14em] text-muted-foreground">Last result</dt>
                  <dd className="mt-1">{last == null || last === "" ? "No execution yet" : String(last)}</dd>
                </div>
              </dl>
            </li>
          );
        })}
        <li className="py-6">
          <div className="flex flex-wrap items-baseline justify-between gap-3">
            <Link href="/evaluations" className="font-serif text-2xl hover:text-[#c87046]">
              Evaluation
            </Link>
            <Badge
              tone={
                pipeline.evaluation === "COMPLETED" ? "ok" : pipeline.evaluation === "FAILED" ? "bad" : pipeline.evaluation === "RUNNING" ? "warn" : "neutral"
              }
            >
              {pipeline.evaluation}
            </Badge>
          </div>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-muted-foreground">
            Quality gate for workspace, syntax, tests, requirements, review, and preview health.
          </p>
          <p className="mt-3 text-xs text-muted-foreground">
            {latestEval
              ? `Latest ${latestEval.status}${latestEval.score === null ? "" : ` · score ${latestEval.score}`}`
              : "No evaluation available yet."}
          </p>
        </li>
      </ul>
    </div>
  );
}
