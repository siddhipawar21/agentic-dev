"use client";

import Link from "next/link";
import { Card } from "@/components/ui/card";
import { Brain, Code2, FlaskConical, ScanSearch } from "lucide-react";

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
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Agents</h1>
      <div className="grid gap-4 md:grid-cols-2">
        {agents.map((a) => (
          <Link key={a.slug} href={`/agents/${a.slug}`}>
            <Card className="h-full transition hover:border-foreground/30">
              <a.icon className="h-5 w-5 text-muted-foreground" />
              <h2 className="mt-3 text-lg font-semibold">{a.title}</h2>
              <p className="mt-2 text-sm text-muted-foreground">{a.purpose}</p>
              <ul className="mt-3 list-disc pl-4 text-sm text-muted-foreground">
                {a.responsibilities.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  );
}
