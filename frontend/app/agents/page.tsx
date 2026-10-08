"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Card } from "@/components/ui/card";
import { Brain, Code2, FlaskConical, ScanSearch } from "lucide-react";
import { api } from "@/lib/api";
import { useActiveRun } from "@/components/active-run-provider";
import { agentPipelineStates } from "@/lib/workflow-visual";

const agents = [
  {
    slug: "planner",
    title: "Planner",
    icon: Brain,
    purpose: "Understand the request, structure tasks, and produce a development plan.",
    responsibilities: ["Requirements analysis", "Task breakdown", "Dependencies", "Memory retrieval"],
  },
  {
    slug: "coder",
    title: "Coder",
    icon: Code2,
    purpose: "Generate implementation files in a sandboxed workspace.",
    responsibilities: ["Follow the plan", "Write files under generated_projects/<id>/", "Prepare tests"],
  },
  {
    slug: "tester",
    title: "Tester",
    icon: FlaskConical,
    purpose: "Inspect structure and actually execute pytest when tests exist.",
    responsibilities: ["Run allowlisted pytest", "Capture logs", "Never invent pass/fail"],
  },
  {
    slug: "reviewer",
    title: "Reviewer",
    icon: ScanSearch,
    purpose: "Judge implementation quality against the plan and test evidence.",
    responsibilities: ["Code quality", "Architectural issues", "Plan compliance"],
  },
];

export default function AgentsPage() {
  const [stats, setStats] = useState<Record<string, Record<string, unknown>> | null>(null);
  const { run } = useActiveRun();
  const pipeline = agentPipelineStates(run?.phase, run?.status);

  useEffect(() => {
    api.agents.stats().then(setStats).catch(() => setStats(null));
  }, []);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Agents</h1>
      <div className="grid gap-4 md:grid-cols-2">
        {agents.map((a) => {
          const live = stats?.[a.slug] || {};
          return (
            <Link key={a.slug} href={`/agents/${a.slug}`}>
              <Card className="h-full transition hover:border-foreground/30">
                <a.icon className="h-5 w-5 text-muted-foreground" />
                <h2 className="mt-3 text-lg font-semibold">{a.title}</h2>
                <p className="mt-1 text-xs uppercase tracking-[0.14em] text-[#c87046]">
                  {pipeline[a.slug as "planner" | "coder" | "tester" | "reviewer"]}
                  {run ? ` · iter ${run.iteration_count}` : ""}
                </p>
                <p className="mt-2 text-sm text-muted-foreground">{a.purpose}</p>
                <ul className="mt-3 list-disc pl-4 text-sm text-muted-foreground">
                  {a.responsibilities.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
                <dl className="mt-4 grid grid-cols-2 gap-2 text-xs">
                  {Object.entries(live).map(([k, v]) => (
                    <div key={k}>
                      <dt className="text-muted-foreground">{k.replaceAll("_", " ")}</dt>
                      <dd className="font-medium">{v === null || v === undefined ? "—" : String(v)}</dd>
                    </div>
                  ))}
                  {!stats && <p className="col-span-2 text-muted-foreground">Execution history loads from the backend.</p>}
                </dl>
              </Card>
            </Link>
          );
        })}
      </div>
    </div>
  );
}
