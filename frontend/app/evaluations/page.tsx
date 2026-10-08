"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { Evaluation, WorkflowRun } from "@/types";
import { Badge, Card } from "@/components/ui/card";

export default function EvaluationsPage() {
  const [rows, setRows] = useState<{ run: WorkflowRun; evals: Evaluation[] }[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.workflow
      .list()
      .then(async (runs) => {
        const packed = await Promise.all(runs.slice(0, 20).map(async (run) => ({ run, evals: await api.evaluation(run.id) })));
        setRows(packed);
      })
      .catch((e) => setError(e.message));
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <p className="text-[11px] uppercase tracking-[0.18em] text-muted-foreground">Quality gate</p>
        <h1 className="mt-1 font-serif text-3xl tracking-tight">Evaluations</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Workspace · Syntax · Tests · Requirements · Review · Preview health. Scores appear only when an evaluator produced a numeric score.
        </p>
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
      {rows.length === 0 && <p className="text-sm text-muted-foreground">No evaluation available yet.</p>}
      <div className="grid gap-4">
        {rows.map(({ run, evals }) => {
          const latest = evals.at(-1);
          return (
            <Card key={run.id}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Link href={`/evaluations/${run.id}`} className="font-mono text-sm underline">
                  {run.id}
                </Link>
                <div className="flex gap-2">
                  {run.demo_mode ? <Badge tone="demo">DEMO RUN</Badge> : <Badge tone="ok">REAL RUN</Badge>}
                  <Badge tone={!latest ? "neutral" : latest.status === "PASS" ? "ok" : "bad"}>{latest?.status || "PENDING"}</Badge>
                </div>
              </div>
              <p className="mt-2 text-xs text-muted-foreground">
                Iterations recorded: {evals.length || 0} · Latest score: {latest?.score ?? "Not measured"}
              </p>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
