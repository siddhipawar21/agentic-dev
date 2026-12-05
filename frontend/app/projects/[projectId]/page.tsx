"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { toast } from "sonner";
import { api } from "@/lib/api";
import type { Project, WorkflowRun } from "@/types";
import { Badge, Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

const KINDS = [
  ["feature", "New functional requirement"],
  ["bugfix", "Bug fix"],
  ["ui", "UI improvement"],
  ["performance", "Performance improvement"],
  ["security", "Security improvement"],
  ["integration", "New integration"],
  ["database", "Database change"],
  ["refactor", "Refactoring"],
  ["testing", "Testing improvement"],
  ["preview", "Preview or deployment change"],
] as const;

export default function ProjectHistoryPage() {
  const params = useParams<{ projectId: string }>();
  const router = useRouter();
  const id = params.projectId;
  const [project, setProject] = useState<Project | null>(null);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [dirty, setDirty] = useState(false);
  const [request, setRequest] = useState("");
  const [kind, setKind] = useState<(typeof KINDS)[number][0]>("feature");
  const [compareLeft, setCompareLeft] = useState("");
  const [compareRight, setCompareRight] = useState("");
  const [comparison, setComparison] = useState<string>("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  function load() {
    setError(null);
    api.projects
      .get(id)
      .then((item) => {
        setProject(item);
        setName(item.name);
        setDescription(item.description || "");
        setDirty(false);
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Project could not be loaded."));
    api.projects.runs(id).then(setRuns).catch((e) => setError(e instanceof Error ? e.message : "Runs could not be loaded."));
  }

  useEffect(() => {
    load();
    // Reload when the project id changes. load closes over the latest id.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  async function saveDetails() {
    setBusy("save");
    try {
      const updated = await api.projects.update(id, { name, description });
      setProject(updated);
      setDirty(false);
      toast.success("Project details saved.");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not save project details.");
    } finally {
      setBusy(null);
    }
  }

  async function startContinuation() {
    if (request.trim().length < 8) {
      toast.error("Describe the new requirement in at least 8 characters.");
      return;
    }
    setBusy("continue");
    try {
      const run = await api.projects.continue(id, { user_request: request.trim(), requirement_kind: kind });
      toast.success("A new iteration was created for this project.");
      router.push(`/runs/${run.id}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not continue this project.");
    } finally {
      setBusy(null);
    }
  }

  async function removeProject() {
    setBusy("delete");
    try {
      await api.projects.remove(id);
      toast.success("Project deleted.");
      router.push("/projects");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not delete this project.");
    } finally {
      setBusy(null);
      setConfirmDelete(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-[11px] uppercase tracking-[0.18em] text-muted-foreground">Project</p>
          <h1 className="font-serif text-3xl">{project?.name || "Project"}</h1>
          <p className="text-sm text-muted-foreground">Continue development on the saved files. A new requirement creates a new run on this same project.</p>
        </div>
        <Button asChild variant="outline">
          <Link href="/projects">All projects</Link>
        </Button>
      </div>
      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      {!project && !error && <p className="text-sm text-muted-foreground">Loading project…</p>}

      {project && (
        <Card>
          <div className="grid gap-3 md:grid-cols-2">
            <label className="text-sm">
              Name
              <input
                value={name}
                onChange={(event) => {
                  setName(event.target.value);
                  setDirty(true);
                }}
                className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3"
              />
            </label>
            <label className="text-sm">
              Description
              <input
                value={description}
                onChange={(event) => {
                  setDescription(event.target.value);
                  setDirty(true);
                }}
                className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3"
              />
            </label>
          </div>
          <p className="mt-3 text-xs text-muted-foreground">
            {project.technology_preferences || "Stack not recorded"} · {project.file_count ?? 0} generated files · {project.archived_at ? "Archived" : "Active"}
            {dirty ? " · Unsaved changes" : ""}
          </p>
          <p className="mt-1 font-mono text-[11px] text-muted-foreground">{id}</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Button size="sm" disabled={!dirty || busy === "save"} onClick={saveDetails}>
              {busy === "save" ? "Saving…" : "Save details"}
            </Button>
            <Button asChild size="sm" variant="outline">
              <a href={api.projects.downloadUrl(id)}>Export files</a>
            </Button>
            <Button asChild size="sm" variant="outline">
              <Link href={`/files/${id}`}>View files</Link>
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={async () => {
                try {
                  const copy = await api.projects.duplicate(id);
                  toast.success("Duplicated. History and memory were reset; safe files were copied.");
                  router.push(`/projects/${copy.id}`);
                } catch (e) {
                  toast.error(e instanceof Error ? e.message : "Could not duplicate this project.");
                }
              }}
            >
              Duplicate
            </Button>
            {project.archived_at ? (
              <Button size="sm" variant="outline" onClick={async () => { await api.projects.restore(id); toast.success("Project restored."); load(); }}>
                Restore
              </Button>
            ) : (
              <Button size="sm" variant="outline" onClick={async () => { await api.projects.archive(id); toast.success("Project archived."); load(); }}>
                Archive
              </Button>
            )}
            <Button size="sm" variant="destructive" onClick={() => setConfirmDelete(true)}>
              Delete
            </Button>
          </div>
          {confirmDelete && (
            <div className="mt-4 rounded-lg border border-destructive/40 p-3 text-sm" role="dialog" aria-modal="false" aria-labelledby="delete-title">
              <p id="delete-title" className="font-medium">Delete this project permanently?</p>
              <p className="mt-1 text-muted-foreground">
                This removes the project record, its workflow runs, project memory metadata, and generated files. It does not delete other projects.
              </p>
              <div className="mt-3 flex gap-2">
                <Button size="sm" variant="destructive" disabled={busy === "delete"} onClick={removeProject}>
                  {busy === "delete" ? "Deleting…" : "Delete permanently"}
                </Button>
                <Button size="sm" variant="outline" onClick={() => setConfirmDelete(false)}>
                  Keep project
                </Button>
              </div>
            </div>
          )}
        </Card>
      )}

      <Card>
        <h2 className="font-semibold">Add requirements</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          The next run keeps this project&apos;s files and asks for a change plan before editing. Existing behavior stays in place unless the new requirement needs it.
        </p>
        <label className="mt-3 block text-sm">
          Requirement type
          <select value={kind} onChange={(event) => setKind(event.target.value as typeof kind)} className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3">
            {KINDS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="mt-3 block text-sm">
          What should change?
          <textarea
            value={request}
            onChange={(event) => setRequest(event.target.value)}
            rows={4}
            className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2"
            placeholder="Add attendance tracking and export attendance reports to CSV."
          />
        </label>
        <Button className="mt-3" disabled={busy === "continue" || Boolean(project?.archived_at)} onClick={startContinuation}>
          {busy === "continue" ? "Starting iteration…" : "Continue development"}
        </Button>
        {project?.archived_at && <p className="mt-2 text-xs text-muted-foreground">Restore the project before adding requirements.</p>}
      </Card>

      <section className="space-y-3">
        <h2 className="font-semibold">Workflow runs</h2>
        {runs.length === 0 && <Card>No runs yet for this project.</Card>}
        {runs.map((run, index) => (
          <Card key={run.id}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold">Run {runs.length - index}</h3>
              <Badge tone={run.status === "completed" ? "ok" : run.status === "failed" || run.status === "timed_out" ? "bad" : "neutral"}>{run.status}</Badge>
            </div>
            <p className="mt-1 text-xs text-muted-foreground">
              {run.phase || "Phase not recorded"} · Iterations {run.iteration_count}/{run.max_iterations} · Started {run.started_at ? new Date(run.started_at).toLocaleString() : "Not recorded"} · Ended{" "}
              {run.completed_at ? new Date(run.completed_at).toLocaleString() : "Not recorded"}
            </p>
            {run.latest_diagnostic && <p className="mt-2 text-xs text-muted-foreground">{run.latest_diagnostic}</p>}
            <div className="mt-3 flex flex-wrap gap-2">
              <Button asChild size="sm" variant="outline">
                <Link href={`/runs/${run.id}`}>View run</Link>
              </Button>
              <Button asChild size="sm" variant="outline">
                <Link href={`/evaluations/${run.id}`}>Evaluation</Link>
              </Button>
              <button type="button" className="text-xs underline-offset-4 hover:underline" onClick={() => setCompareLeft(run.id)}>
                Compare as earlier
              </button>
              <button type="button" className="text-xs underline-offset-4 hover:underline" onClick={() => setCompareRight(run.id)}>
                Compare as later
              </button>
            </div>
          </Card>
        ))}
        {runs.length > 1 && (
          <Card>
            <h3 className="font-semibold">Compare runs</h3>
            <p className="mt-1 text-xs text-muted-foreground">
              Earlier {compareLeft || "not selected"} · Later {compareRight || "not selected"}
            </p>
            <Button
              className="mt-3"
              size="sm"
              variant="outline"
              disabled={!compareLeft || !compareRight}
              onClick={async () => {
                try {
                  const result = await api.projects.compare(id, compareLeft, compareRight);
                  const added = Array.isArray(result.added) ? result.added.join(", ") : "Not recorded";
                  const removed = Array.isArray(result.removed) ? result.removed.join(", ") : "Not recorded";
                  setComparison(`Added: ${added || "none"}. Removed: ${removed || "none"}. ${String(result.note || "")}`);
                } catch (e) {
                  setComparison(e instanceof Error ? e.message : "Comparison is not available.");
                }
              }}
            >
              Compare selected runs
            </Button>
            {comparison && <p className="mt-3 text-sm">{comparison}</p>}
          </Card>
        )}
      </section>

      <Card>
        <h2 className="font-semibold">Existing requirements</h2>
        <p className="mt-2 whitespace-pre-wrap text-sm text-muted-foreground">{project?.requirements || "No requirements recorded."}</p>
      </Card>
    </div>
  );
}
