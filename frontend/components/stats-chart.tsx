"use client";

import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Stats } from "@/types";

export function StatsChart({ stats }: { stats: Stats | null }) {
  if (!stats) {
    return <p className="text-sm text-muted-foreground">No data yet</p>;
  }
  const data = [
    { name: "Projects", value: stats.projects },
    { name: "Active", value: stats.active_runs },
    { name: "Eval PASS", value: stats.successful_evaluations },
    { name: "Events", value: stats.agent_executions },
    { name: "Memory", value: stats.memory_entries },
  ];
  const allZero = data.every((d) => d.value === 0);
  if (allZero) {
    return <p className="text-sm text-muted-foreground">No data yet — counters stay at 0 until real runs occur.</p>;
  }
  return (
    <div className="h-56 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data}>
          <XAxis dataKey="name" tick={{ fontSize: 11 }} />
          <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
          <Tooltip />
          <Bar dataKey="value" fill="hsl(var(--foreground))" fillOpacity={0.72} radius={4} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
