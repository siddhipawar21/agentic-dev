"use client";

import { FormEvent, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge, Card } from "@/components/ui/card";
import { toast } from "sonner";

type ScenarioId = "successful_run" | "test_failure" | "reviewer_failure" | "evaluation_failure" | "memory_retrieval";

const SCENARIOS: { id: ScenarioId; title: string; flow: string; request: string; name: string; maxIterations: number }[] = [
  { id: "successful_run", title: "Successful Run", flow: "Planner → approval → Coder → Tester → Reviewer → Evaluation PASS → live preview", name: "Student Management API", request: "Build a REST API for managing student records with CRUD operations, validation, and tests.", maxIterations: 3 },
  { id: "test_failure", title: "Test Failure", flow: "Tester FAIL → feedback → Coder re-execution → PASS", name: "Demo: Test failure then recovery", request: "Build student records with tests. First coding pass should fail pytest, then recover.", maxIterations: 3 },
  { id: "reviewer_failure", title: "Reviewer Failure", flow: "Reviewer FAIL → re-review → PASS", name: "Demo: Reviewer failure then recovery", request: "Build student records, demonstrate a reviewer rejection, then a successful re-review.", maxIterations: 3 },
  { id: "evaluation_failure", title: "Evaluation Failure", flow: "Evaluation FAIL → Coder restores README → PASS", name: "Demo: Evaluation failure then recovery", request: "Build student records that fail evaluation on missing README, then recover.", maxIterations: 3 },
  { id: "memory_retrieval", title: "Memory Retrieval", flow: "SQLite + ChromaDB retrieval then successful run", name: "Demo: Memory-grounded development", request: "Continue student records using prior memory about StudentStore, pytest, and README.", maxIterations: 3 },
];

function sleep(ms: number) {
  return new Promise((r) => setTimeout(r, ms));
}

export default function NewProjectPage() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scenario, setScenario] = useState<ScenarioId>("successful_run");
  const [plan, setPlan] = useState<Record<string, unknown> | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [changes, setChanges] = useState("");
  const selected = useMemo(() => SCENARIOS.find((s) => s.id === scenario) || SCENARIOS[0], [scenario]);

  async function waitForPlan(id: string) {
    for (let i = 0; i < 80; i += 1) {
      const st = await api.workflow.status(id);
      if (st.status === "awaiting_plan_approval") {
        const preview = await api.workflow.getPlan(id);
        setPlan(preview.plan);
        setRunId(id);
        return;
      }
      if (st.status === "failed" || st.status === "cancelled") {
        throw new Error(st.error_message || `Run ${st.status} before a plan was ready`);
      }
      await sleep(250);
    }
    throw new Error("Timed out waiting for the planner to pause for approval");
  }

  async function createAndPlan(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const user_request = String(fd.get("user_request") || "");
    setBusy(true);
    setError(null);
    try {
      const project = await api.projects.create({
        name: String(fd.get("name") || ""),
        description: String(fd.get("description") || selected.title),
        requirements: String(fd.get("requirements") || ""),
        technology_preferences: String(fd.get("tech") || ""),
        repository: String(fd.get("repository") || ""),
        evaluation_criteria: String(fd.get("criteria") || ""),
        max_iterations: Number(fd.get("max_iterations") || selected.maxIterations),
        user_request,
      });
      const run = await api.workflow.run({
        project_id: project.id,
        user_request,
        max_iterations: Number(fd.get("max_iterations") || selected.maxIterations),
      });
      await waitForPlan(run.id);
      toast.success("Project created successfully. Plan is ready for review.");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Project creation failed";
      setError(msg);
      toast.error(msg);
    } finally {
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

  async function tryDemo() {
    setBusy(true);
    setError(null);
    try {
      const project = await api.projects.demoStudent();
      const run = await api.workflow.run({
        project_id: project.id,
        user_request: "Build a REST API for managing student records with CRUD operations, validation, and tests.",
      });
      await waitForPlan(run.id);
      toast.message("Student Management API plan is ready for approval");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Demo template failed";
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
        <Button type="button" variant="outline" onClick={() => void tryDemo()} disabled={busy}>
          Start Student Management REST API
        </Button>
        <label className="block text-sm font-medium">
          Demo scenario
          <select
            className="mt-1 h-10 w-full min-w-0 rounded-lg border border-border bg-background px-2 text-sm"
            value={scenario}
            onChange={(e) => setScenario(e.target.value as ScenarioId)}
            aria-label="Demo scenario"
          >
            {SCENARIOS.map((s) => (
              <option key={s.id} value={s.id}>
                {s.title}
              </option>
            ))}
          </select>
          <span className="mt-1 block text-xs text-muted-foreground">{selected.flow}</span>
        </label>
        <label className="block text-sm font-medium">Project name
          <input required name="name" defaultValue={selected.name} className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3" />
        </label>
        <label className="block text-sm font-medium">Description
          <input name="description" defaultValue={selected.title} className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3" />
        </label>
        <label className="block text-sm font-medium">Requirements
          <textarea name="requirements" rows={3} className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2" />
        </label>
        <label className="block text-sm font-medium">Describe what you want to build…
          <textarea required name="user_request" minLength={8} rows={7} defaultValue={selected.request} className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2 font-mono text-sm" />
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
          <input name="max_iterations" type="number" min={1} max={10} defaultValue={selected.maxIterations} className="mt-1 h-10 w-32 rounded-lg border border-border bg-background px-3" />
        </label>
        {error && <p className="text-sm text-destructive">{error}</p>}
        <Button type="submit" variant="accent" disabled={busy}>{busy ? "Planning…" : "Generate plan preview"}</Button>
      </form>
      <Card>
        <h2 className="text-sm font-semibold">PLAN READY FOR REVIEW</h2>
        {!plan && <p className="mt-3 text-sm text-muted-foreground">The Planner runs inside LangGraph and pauses at AWAITING_PLAN_APPROVAL. Approve to start Coder.</p>}
        {plan && (
          <div className="mt-3 space-y-3 text-sm">
            {plan.demo_simulated ? <Badge tone="demo">DEMO MODE — plan text simulated, files/tests/preview are real</Badge> : <Badge tone="ok">Live planner</Badge>}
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
