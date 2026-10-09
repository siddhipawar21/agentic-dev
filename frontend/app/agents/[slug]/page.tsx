"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { api } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

const COPY: Record<string, { title: string; purpose: string; extra: string }> = {
  planner: {
    title: "Planner Agent",
    purpose: "Turns a software request into a structured plan. Does not write production code.",
    extra: "Outputs project_goal, requirements, tasks, dependencies, technical_notes, expected_output.",
  },
  coder: {
    title: "Coder Agent",
    purpose: "Implements the plan as files inside a restricted workspace.",
    extra: "Path traversal is blocked. Generated artifacts are git-initialized locally.",
  },
  tester: {
    title: "Tester Agent",
    purpose: "Executes pytest in the project workspace with a timeout and sanitized environment.",
    extra: "Status is derived from the process, not from an LLM claiming success.",
  },
  reviewer: {
    title: "Reviewer Agent",
    purpose: "Reviews plan compliance, tests, and code quality.",
    extra: "Cannot approve when tests failed.",
  },
};

export default function AgentDetailPage() {
  const { slug } = useParams<{ slug: string }>();
  const meta = COPY[slug];
  const [recent, setRecent] = useState<{ agent: string; output: Record<string, unknown>; iteration: number }[]>([]);

  useEffect(() => {
    api.workflow.list().then(async (runs) => {
      const items: typeof recent = [];
      for (const run of runs.slice(0, 5)) {
        const o = await api.workflow.outputs(run.id);
        for (const row of o.outputs) {
          if (row.agent === slug) items.push(row);
        }
      }
      setRecent(items.slice(0, 8));
    });
  }, [slug]);

  if (!meta) {
    return (
      <div className="space-y-4">
        <h1 className="font-serif text-3xl tracking-tight">Agent not found</h1>
        <p className="text-sm text-muted-foreground">That agent is not part of the Planner → Coder → Tester → Reviewer pipeline.</p>
        <Button asChild variant="outline">
          <Link href="/agents">Back to Agents</Link>
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <h1 className="font-serif text-3xl tracking-tight">{meta.title}</h1>
      <p className="text-muted-foreground">{meta.purpose}</p>
      <p className="text-sm">{meta.extra}</p>
      <Card>
        <h2 className="text-sm font-semibold">Recent executions</h2>
        {recent.length === 0 && <p className="mt-2 text-sm text-muted-foreground">No executions stored yet.</p>}
        <div className="mt-3 space-y-3">
          {recent.map((r, i) => (
            <pre key={i} className="max-h-48 overflow-auto rounded-lg bg-muted p-2 font-mono text-[11px]">
              iter {r.iteration}: {JSON.stringify(r.output, null, 2)}
            </pre>
          ))}
        </div>
      </Card>
    </div>
  );
}
