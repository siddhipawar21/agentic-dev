"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { planPollFailure, planPollOutcome } from "@/lib/plan-approval";
import { resolveProviderStatus } from "@/lib/provider-status";
import { Button } from "@/components/ui/button";
import { Badge, Card } from "@/components/ui/card";
import { toast } from "sonner";

function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

export default function NewProjectPage() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [providerReady, setProviderReady] = useState(false);
  const [providerNote, setProviderNote] = useState("Checking model provider…");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [requestText, setRequestText] = useState("");
  const [plan, setPlan] = useState<Record<string, unknown> | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [changes, setChanges] = useState("");
  const projectIdRef = useRef<string | null>(null);
  const submitLock = useRef(false);

  useEffect(() => {
    api.health()
      .then((health) => {
        const status = resolveProviderStatus(health, null);
        setProviderReady(status.canStart);
        setProviderNote(status.note);
      })
      .catch(async (healthErr) => {
        try {
          const integ = await api.integrations();
          const status = resolveProviderStatus(null, integ, healthErr);
          setProviderReady(status.canStart);
          setProviderNote(status.note);
        } catch {
          const status = resolveProviderStatus(null, null, healthErr);
          setProviderReady(status.canStart);
          setProviderNote(status.note);
        }
      });
  }, []);

  async function waitForPlan(id: string) {
    let lastPhase = "";
    for (let i = 0; i < 80; i += 1) {
      const st = await api.workflow.status(id);
      lastPhase = st.phase || st.status;
      const outcome = planPollOutcome(st);
      if (outcome === "ready") {
        const preview = await api.workflow.getPlan(id);
        setPlan(preview.plan);
        setRunId(id);
        return;
      }
      if (outcome === "failed") {
        throw new Error(planPollFailure(st));
      }
      await sleep(250);
    }
    throw new Error(
      lastPhase
        ? `Timed out waiting for the planner to pause for approval. Last phase: ${lastPhase}.`
        : "Timed out waiting for the planner to pause for approval",
    );
  }

  async function createAndPlan(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const requirements = String(fd.get("requirements") || "").trim();
    const projectName = name.trim();
    const projectDescription = description.trim();
    const user_request = requestText.trim()
      || [projectName, projectDescription, requirements].filter(Boolean).join("\n");
    if (submitLock.current) return;
    submitLock.current = true;
    setBusy(true);
    setError(null);
    const maxIterations = Number(fd.get("max_iterations") || 3);
    if (!providerReady) {
      const msg = `Cannot start. ${providerNote}`;
      setError(msg);
      toast.error(msg);
      submitLock.current = false;
      setBusy(false);
      return;
    }
    const fields = {
      name: projectName,
      description: projectDescription,
      requirements: String(fd.get("requirements") || ""),
      technology_preferences: String(fd.get("tech") || ""),
      evaluation_criteria: String(fd.get("criteria") || ""),
    };
    try {
      let projectId = projectIdRef.current;
      if (!projectId) {
        const project = await api.projects.create({
          ...fields,
          repository: String(fd.get("repository") || ""),
          max_iterations: maxIterations,
          user_request,
        });
        projectId = project.id;
        projectIdRef.current = projectId;
      } else {
        await api.projects.update(projectId, fields);
      }
      const run = await api.workflow.run({
        project_id: projectId,
        user_request,
        max_iterations: maxIterations,
      });
      setRunId(run.id);
      await waitForPlan(run.id);
      toast.success("Project created successfully. Plan is ready for review.");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Project creation failed";
      setError(msg);
      toast.error(msg);
    } finally {
      submitLock.current = false;
      setBusy(false);
    }
  }

  async function approve() {
    if (!runId) return;
    setBusy(true);
    try {
      await api.workflow.approvePlan(runId);
      toast.success("Plan approved. Execution started.");
      router.push(`/runs/${runId}`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Plan approval failed";
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  }

  async function requestChanges() {
    if (!runId || !changes.trim()) return;
    setBusy(true);
    try {
      const updated = await api.workflow.modifyPlan(runId, changes.trim());
      setPlan(updated.plan);
      setChanges("");
      toast.message("Plan revised — still awaiting approval");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not modify plan";
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  }

  const apis = (plan?.apis as Array<{ method?: string; path?: string }>) || [];
  const files = (plan?.files as string[]) || [];
  const testing = (plan?.testing as string[]) || [];
  const evaluation = (plan?.evaluation as string[]) || [];
  const backend = (plan?.backend as Record<string, string>) || {};
  const frontend = (plan?.frontend as Record<string, unknown>) || {};

  return (
    <div className="grid min-w-0 gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,340px)]">
      <form className="space-y-4" onSubmit={createAndPlan}>
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-2xl font-semibold">New development request</h1>
          <Badge>PLAN → APPROVE → EXECUTE → VERIFY</Badge>
        </div>
        <p className="text-xs text-muted-foreground">Provider: {providerNote}. The API key stays on the server.</p>
        <label className="block text-sm font-medium">Project name
          <input required name="name" value={name} onChange={(e) => setName(e.target.value)} className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3" />
        </label>
        <label className="block text-sm font-medium">Description
          <input name="description" value={description} onChange={(e) => setDescription(e.target.value)} className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3" />
        </label>
        <label className="block text-sm font-medium">Requirements
          <textarea name="requirements" rows={3} className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2" />
        </label>
        <label className="block text-sm font-medium">Describe what you want to build…
          <textarea required name="user_request" minLength={8} rows={7} value={requestText} onChange={(e) => setRequestText(e.target.value)} className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2 font-mono text-sm" />
        </label>
        <div className="grid gap-4 md:grid-cols-2">
          <label className="block text-sm font-medium">Technology preferences
            <input name="tech" defaultValue="Python, FastAPI, pytest" className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3" />
          </label>
          <label className="block text-sm font-medium">Repository
            <input name="repository" className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3" />
          </label>
        </div>
        <label className="block text-sm font-medium">Evaluation criteria
          <textarea name="criteria" rows={2} defaultValue="Tests must execute and pass. README required." className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2" />
        </label>
        <label className="block text-sm font-medium">Maximum iterations
          <input name="max_iterations" type="number" min={1} max={10} defaultValue={3} className="mt-1 h-10 w-32 rounded-lg border border-border bg-background px-3" />
        </label>
        {error && <p className="text-sm text-destructive">{error}</p>}
        <Button type="submit" variant="accent" disabled={busy}>{busy ? "Planning…" : "Generate plan preview"}</Button>
      </form>
      <Card>
        <h2 className="text-sm font-semibold">PLAN READY FOR REVIEW</h2>
        {!plan && <p className="mt-3 text-sm text-muted-foreground">The Planner runs inside LangGraph and pauses at AWAITING_PLAN_APPROVAL. Approve to start Coder.</p>}
        {plan && (
          <div className="mt-3 space-y-3 text-sm">
            <Badge tone="ok">{providerNote}</Badge>
            <p><span className="font-medium">Project:</span> {String(plan.project_goal || "")}</p>
            <p><span className="font-medium">Backend:</span> {String(backend.framework || "FastAPI")}</p>
            <p><span className="font-medium">Database:</span> {String((plan.database as { type?: string } | undefined)?.type || backend.database || "")}</p>
            <p><span className="font-medium">Frontend:</span> {String(frontend.ui_approach || "None")}</p>
            {apis.length > 0 && (
              <div>
                <p className="font-medium">APIs</p>
                <ul className="list-disc pl-4 text-muted-foreground">
                  {apis.map((a, i) => <li key={i}>{a.method} {a.path}</li>)}
                </ul>
              </div>
            )}
            {files.length > 0 && (
              <div>
                <p className="font-medium">Files</p>
                <ul className="list-disc pl-4 text-muted-foreground">
                  {files.map((f) => <li key={f}>{f}</li>)}
                </ul>
              </div>
            )}
            {testing.length > 0 && (
              <p><span className="font-medium">Testing:</span> {testing.join(", ")}</p>
            )}
            {evaluation.length > 0 && (
              <p><span className="font-medium">Evaluation:</span> {evaluation.join("; ")}</p>
            )}
            <label className="block text-xs font-medium">Request changes
              <textarea value={changes} onChange={(e) => setChanges(e.target.value)} rows={3} placeholder="Add authentication. Use PostgreSQL instead of SQLite." className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2 text-sm" />
            </label>
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => void approve()} disabled={busy}>Approve & Start Development</Button>
              <Button variant="outline" onClick={() => void requestChanges()} disabled={busy || !changes.trim()}>Request Changes</Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
