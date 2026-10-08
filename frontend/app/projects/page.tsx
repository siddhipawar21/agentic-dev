"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { Project, WorkflowRun } from "@/types";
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
    <div className="space-y-8">
      <div className="flex items-end justify-between gap-4">
        <div>
          <p className="text-[11px] uppercase tracking-[0.18em] text-muted-foreground">Workspace</p>
          <h1 className="mt-1 font-serif text-3xl tracking-tight">Projects</h1>
        </div>
        <Button asChild>
          <Link href="/projects/new">Start new project</Link>
        </Button>
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
      {projects && projects.length === 0 && (
        <div className="py-16">
          <p className="font-serif text-2xl">Your software projects will appear here.</p>
          <p className="mt-2 text-sm text-muted-foreground">No projects yet.</p>
        </div>
      )}
      <ul className="divide-y divide-border/70">
        {projects?.map((p) => (
          <li key={p.id} className="py-5">
            <h2 className="font-serif text-xl">{p.name}</h2>
            <p className="mt-1 text-sm text-muted-foreground">{p.description || p.requirements || "No description"}</p>
            <p className="mt-2 text-xs text-muted-foreground">
              Created {new Date(p.created_at).toLocaleString()}
              {latest[p.id] ? ` · Latest ${latest[p.id].status} (${latest[p.id].phase || "—"})` : " · No runs yet"}
            </p>
            <div className="mt-3 flex gap-3 text-sm">
              <Link className="underline-offset-4 hover:underline" href={`/projects/${p.id}`}>
                History
              </Link>
              <Link className="underline-offset-4 hover:underline" href={`/files/${p.id}`}>
                Files
              </Link>
              <Link className="underline-offset-4 hover:underline" href={`/memory?project=${p.id}`}>
                Memory
              </Link>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
