"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { Health, Stats } from "@/types";
import { Button } from "@/components/ui/button";
import { Badge, Card } from "@/components/ui/card";
import { SystemScene } from "@/components/system-scene";
import { StatsChart } from "@/components/stats-chart";

export default function DashboardPage() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.stats(), api.health()])
      .then(([s, h]) => {
        setStats(s);
        setHealth(h);
      })
      .catch((e) => setError(e.message));
  }, []);

  const items = [
    { label: "Projects", value: stats?.projects ?? 0 },
    { label: "Active runs", value: stats?.active_runs ?? 0 },
    { label: "Successful evaluations", value: stats?.successful_evaluations ?? 0 },
    { label: "Agent executions", value: stats?.agent_executions ?? 0 },
    { label: "Memory entries", value: stats?.memory_entries ?? 0 },
  ];

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">Build software with a team of AI agents</h1>
          <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
            FastAPI receives the request. LangGraph coordinates Planner, Coder, Tester, and Reviewer. Dual memory informs each
            stage. The evaluation harness decides PASS or FAIL with targeted re-execution.
          </p>
        </div>
        <div className="flex gap-2">
          <Button asChild variant="accent">
            <Link href="/projects/new">Start new development run</Link>
          </Button>
          <Button asChild variant="outline">
            <Link href="/runs">Explore previous runs</Link>
          </Button>
        </div>
      </div>

      {health && (
        <div className="flex flex-wrap gap-2">
          {health.demo_mode ? <Badge tone="demo">DEMO MODE</Badge> : <Badge tone="ok">LIVE LLM</Badge>}
          <Badge>{health.llm_message}</Badge>
        </div>
      )}
      {error && <p className="text-sm text-destructive">Could not load live stats: {error}</p>}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        {items.map((it) => (
          <Card key={it.label}>
            <p className="text-xs uppercase tracking-wide text-muted-foreground">{it.label}</p>
            <p className="mt-2 text-3xl font-semibold">{stats ? it.value : "—"}</p>
            {!stats && <p className="text-xs text-muted-foreground">No data yet</p>}
          </Card>
        ))}
      </div>

      <Card>
        <h2 className="mb-3 text-sm font-semibold">Live counters</h2>
        <StatsChart stats={stats} />
      </Card>

      <SystemScene />
    </div>
  );
}
