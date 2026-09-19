"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { toast } from "sonner";

const stages = ["Planning", "Coding", "Testing", "Review", "Evaluation"];

export default function NewProjectPage() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const user_request = String(fd.get("user_request") || "");
    setBusy(true);
    setError(null);
    try {
      const project = await api.projects.create({
        name: String(fd.get("name") || ""),
        description: String(fd.get("description") || ""),
        requirements: String(fd.get("requirements") || ""),
        technology_preferences: String(fd.get("tech") || ""),
        repository: String(fd.get("repository") || ""),
        evaluation_criteria: String(fd.get("criteria") || ""),
        max_iterations: Number(fd.get("max_iterations") || 3),
        user_request,
      });
      const run = await api.workflow.run({ project_id: project.id, user_request });
      toast.message("Workflow started");
      router.push(`/runs/${run.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start run");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-8 lg:grid-cols-[1fr_280px]">
      <form className="space-y-4" onSubmit={onSubmit}>
        <h1 className="text-2xl font-semibold">New development request</h1>
        <label className="block text-sm font-medium">
          Project name
          <input required name="name" className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3" />
        </label>
        <label className="block text-sm font-medium">
          Description
          <input name="description" className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3" />
        </label>
        <label className="block text-sm font-medium">
          Requirements
          <textarea name="requirements" rows={3} className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2" />
        </label>
        <label className="block text-sm font-medium">
          Describe what you want to build…
          <textarea
            required
            name="user_request"
            minLength={8}
            rows={8}
            placeholder="Build a REST API for managing student records..."
            className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2 font-mono text-sm"
          />
        </label>
        <div className="grid gap-4 md:grid-cols-2">
          <label className="block text-sm font-medium">
            Technology preferences
            <input name="tech" className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3" placeholder="Python, pytest" />
          </label>
          <label className="block text-sm font-medium">
            Repository
            <input name="repository" className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3" placeholder="optional GitHub URL" />
          </label>
        </div>
        <label className="block text-sm font-medium">
          Evaluation criteria
          <textarea name="criteria" rows={3} className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2" placeholder="Tests must pass; README required" />
        </label>
        <label className="block text-sm font-medium">
          Maximum iterations
          <input name="max_iterations" type="number" min={1} max={10} defaultValue={3} className="mt-1 h-10 w-32 rounded-lg border border-border bg-background px-3" />
        </label>
        {error && <p className="text-sm text-destructive">{error}</p>}
        <Button type="submit" variant="accent" disabled={busy}>
          {busy ? "Starting agents…" : "Start AI development"}
        </Button>
      </form>
      <Card>
        <h2 className="text-sm font-semibold">Estimated workflow stages</h2>
        <ol className="mt-4 space-y-3 text-sm">
          {stages.map((s, i) => (
            <li key={s} className="flex gap-3">
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-muted text-xs">{i + 1}</span>
              {s}
            </li>
          ))}
        </ol>
      </Card>
    </div>
  );
}
