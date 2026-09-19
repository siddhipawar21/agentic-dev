"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { Health, Stats } from "@/types";
import { Button } from "@/components/ui/button";
import { Badge, Card } from "@/components/ui/card";
import { StatsChart } from "@/components/stats-chart";
import { ArchitectureDiagram } from "@/components/wallpaper-scene";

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
        <div className="max-w-2xl">
          <h1 className="text-2xl font-semibold tracking-tight">Workspace</h1>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">
            Start a development run, then follow Planner, Coder, Tester, and Reviewer from live backend events. Counters
            below are stored values, not placeholders.
          </p>
        </div>
        <div className="flex gap-2">
          <Button asChild>
            <Link href="/projects/new">New run</Link>
          </Button>
          <Button asChild variant="outline">
            <Link href="/projects/new">Try Student API demo</Link>
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        {health && (health.demo_mode ? <Badge tone="demo">Demo mode</Badge> : <Badge tone="ok">Live LLM</Badge>)}
        {health && <span className="text-xs text-muted-foreground">{health.llm_message}</span>}
        <ArchitectureDiagram />
      </div>
      {error && <p className="text-sm text-destructive">Could not load live stats: {error}</p>}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {items.map((it) => (
          <Card key={it.label} className="p-4">
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">{it.label}</p>
            <p className="mt-2 text-2xl font-semibold tabular-nums">{stats ? it.value : "—"}</p>
          </Card>
        ))}
      </div>

      <Card>
        <h2 className="mb-3 text-sm font-medium">Activity</h2>
        <StatsChart stats={stats} />
      </Card>
    </div>
  );
}
