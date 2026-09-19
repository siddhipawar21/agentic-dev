"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";
import type { Project, WorkflowRun } from "@/types";
import { Badge, Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

export default function ProjectHistoryPage() {
  const params = useParams<{ projectId: string }>();
  const id = params.projectId;
  const [project, setProject] = useState<Project | null>(null);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.projects.get(id).then(setProject).catch((e) => setError(e.message));
    api.projects.runs(id).then(setRuns).catch((e) => setError(e.message));
  }, [id]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{project?.name || "Project"}</h1>
          <p className="text-sm text-muted-foreground">Continuous development — each run belongs to this project.</p>
        </div>
        <Button asChild>
          <Link href="/projects/new">New run on a new project</Link>
        </Button>
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
      <Card>
        <p className="text-sm">{project?.description || project?.requirements}</p>
        <p className="mt-2 font-mono text-xs text-muted-foreground">{id}</p>
      </Card>
      <ol className="space-y-3">
        {runs.length === 0 && <Card>No runs yet for this project.</Card>}
        {runs.map((r, i) => (
          <li key={r.id}>
            <Card>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-semibold">Run {runs.length - i}</h2>
                <Badge tone={r.status === "completed" ? "ok" : r.status === "failed" ? "bad" : "neutral"}>{r.status}</Badge>
              </div>
              <p className="mt-1 text-xs text-muted-foreground">
                Iterations {r.iteration_count}/{r.max_iterations} · {r.demo_mode ? "DEMO / SIMULATED" : "REAL"}
              </p>
              <div className="mt-3 flex gap-2">
                <Button asChild size="sm" variant="outline"><Link href={`/runs/${r.id}`}>Open command center</Link></Button>
                <Button asChild size="sm" variant="outline"><Link href={`/evaluations/${r.id}`}>Evaluation</Link></Button>
              </div>
            </Card>
          </li>
        ))}
      </ol>
    </div>
  );
}
