"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { Project, WorkflowRun } from "@/types";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

export default function ProjectsPage() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [latest, setLatest] = useState<Record<string, WorkflowRun>>({});
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.projects
      .list()
      .then(async (list) => {
        setProjects(list);
        const map: Record<string, WorkflowRun> = {};
        await Promise.all(
          list.map(async (p) => {
            const runs = await api.projects.runs(p.id).catch(() => []);
            if (runs[0]) map[p.id] = runs[0];
          }),
        );
        setLatest(map);
      })
      .catch((e) => setError(e.message));
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">Projects</h1>
        <Button asChild variant="accent">
          <Link href="/projects/new">New project</Link>
        </Button>
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
      {projects && projects.length === 0 && <Card>No projects yet. Start a development run to create one.</Card>}
      <div className="grid gap-4 md:grid-cols-2">
        {projects?.map((p) => (
          <Card key={p.id}>
            <h2 className="font-semibold">{p.name}</h2>
            <p className="mt-1 text-sm text-muted-foreground">{p.description || p.requirements || "No description"}</p>
            <p className="mt-3 font-mono text-xs text-muted-foreground">{p.id}</p>
            <p className="mt-2 text-xs text-muted-foreground">
              Created {new Date(p.created_at).toLocaleString()}
              {latest[p.id]
                ? ` · Latest ${latest[p.id].status} (${latest[p.id].phase || "—"})`
                : " · No runs yet"}
            </p>
            <div className="mt-4 flex gap-2">
              <Button asChild size="sm">
                <Link href={`/projects/${p.id}`}>History</Link>
              </Button>
              <Button asChild size="sm" variant="outline">
                <Link href={`/files/${p.id}`}>Files</Link>
              </Button>
              <Button asChild size="sm" variant="outline">
                <Link href={`/memory?project=${p.id}`}>Memory</Link>
              </Button>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}
