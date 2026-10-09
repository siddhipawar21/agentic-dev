"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";
import type { Evaluation } from "@/types";
import { Badge, Card } from "@/components/ui/card";

export default function EvaluationDetailPage() {
  const { runId } = useParams<{ runId: string }>();
  const [evals, setEvals] = useState<Evaluation[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.evaluation(runId).then(setEvals).catch((e) => setError(e.message));
  }, [runId]);

  const latest = evals.at(-1);

  return (
    <div className="space-y-6">
      <h1 className="break-all text-2xl font-semibold">Evaluation {runId.slice(0, 8)}</h1>
      {error && <p className="text-destructive">{error}</p>}
      {!error && evals.length === 0 && <p className="text-sm text-muted-foreground">No evaluation stored yet for this run.</p>}
      <div className="flex gap-2">
        <Badge tone={!latest ? "neutral" : latest.status === "PASS" ? "ok" : "bad"}>{latest?.status || "PENDING"}</Badge>
        {latest?.demo_simulated && <Badge tone="demo">SIMULATED</Badge>}
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {(latest?.criteria || []).map((c) => (
          <Card key={String(c.name)}>
            <h2 className="font-semibold capitalize">{String(c.name)}</h2>
            <p className="mt-1 text-sm">{String(c.detail)}</p>
            <p className="mt-2 text-xs text-muted-foreground">Score: {c.score === null || c.score === undefined ? "Not measured" : String(c.score)}</p>
            <Badge tone={c.passed ? "ok" : "bad"}>{c.passed ? "PASS" : "FAIL"}</Badge>
          </Card>
        ))}
      </div>
      <Card>
        <h2 className="font-semibold">History</h2>
        <ul className="mt-3 space-y-2">
          {evals.map((ev) => (
            <li key={ev.id} className="rounded-lg border border-border p-3 text-sm">
              Iteration {ev.iteration} — {ev.status} — score {ev.score ?? "Not measured"}
              {ev.failures?.length ? <p className="text-xs text-destructive">{ev.failures.join("; ")}</p> : null}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
