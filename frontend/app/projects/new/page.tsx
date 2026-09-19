"use client";

import { FormEvent, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge, Card } from "@/components/ui/card";
import { toast } from "sonner";

type ScenarioId = "successful_run" | "test_failure" | "reviewer_failure" | "evaluation_failure" | "memory_retrieval";

const SCENARIOS: { id: ScenarioId; title: string; flow: string; request: string; name: string; maxIterations: number }[] = [
  { id: "successful_run", title: "Successful Run", flow: "Planner → Coder → Tester → Reviewer → Evaluation PASS → live preview", name: "Demo: Student Management API", request: "Build a Student Management REST API with create, list, get, update, delete, pytest, and README.", maxIterations: 3 },
  { id: "test_failure", title: "Test Failure", flow: "Tester FAIL → feedback → Coder re-execution → PASS", name: "Demo: Test failure then recovery", request: "Build student records with tests. First coding pass should fail pytest, then recover.", maxIterations: 3 },
  { id: "reviewer_failure", title: "Reviewer Failure", flow: "Reviewer FAIL → re-review → PASS", name: "Demo: Reviewer failure then recovery", request: "Build student records, demonstrate a reviewer rejection, then a successful re-review.", maxIterations: 3 },
  { id: "evaluation_failure", title: "Evaluation Failure", flow: "Evaluation FAIL → Coder restores README → PASS", name: "Demo: Evaluation failure then recovery", request: "Build student records that fail evaluation on missing README, then recover.", maxIterations: 3 },
  { id: "memory_retrieval", title: "Memory Retrieval", flow: "SQLite + ChromaDB retrieval then successful run", name: "Demo: Memory-grounded development", request: "Continue student records using prior memory about StudentStore, pytest, and README.", maxIterations: 3 },
];

export default function NewProjectPage() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scenario, setScenario] = useState<ScenarioId>("successful_run");
  const [plan, setPlan] = useState<Record<string, unknown> | null>(null);
  const [projectId, setProjectId] = useState<string | null>(null);
  const selected = useMemo(() => SCENARIOS.find((s) => s.id === scenario) || SCENARIOS[0], [scenario]);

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
      setProjectId(project.id);
      const preview = await api.workflow.plan({ project_id: project.id, user_request, demo_scenario: scenario });
      setPlan(preview.plan);
      toast.message("Plan preview ready — approve to execute LangGraph");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create plan");
    } finally {
      setBusy(false);
    }
  }

  async function approve() {
    if (!projectId) return;
    setBusy(true);
    try {
      const run = await api.workflow.run({
        project_id: projectId,
        user_request: String((plan?.project_goal as string) || selected.request),
        max_iterations: selected.maxIterations,
        demo_scenario: scenario,
      });
      toast.message("Workflow started");
      router.push(`/runs/${run.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start run");
    } finally {
      setBusy(false);
    }
  }

  async function tryDemo() {
    setBusy(true);
    setError(null);
    try {
      const project = await api.projects.demoStudent();
      const preview = await api.workflow.plan({
        project_id: project.id,
        user_request: "Build a Student Management REST API with CRUD, tests, and README.",
        demo_scenario: "successful_run",
      });
      setProjectId(project.id);
      setPlan(preview.plan);
      toast.message("Student Management API plan is ready");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Demo template failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-8 lg:grid-cols-[1fr_340px]">
      <form className="space-y-4" onSubmit={createAndPlan}>
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-2xl font-semibold">New development request</h1>
          <Badge tone="demo">PLAN → EXECUTE → VERIFY</Badge>
        </div>
        <Button type="button" variant="outline" onClick={() => void tryDemo()} disabled={busy}>
          Try Demo Project — Student Management API
        </Button>
        <fieldset>
          <legend className="text-sm font-medium">Demo scenario</legend>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            {SCENARIOS.map((s) => (
              <label key={s.id} className={`cursor-pointer rounded-xl border bg-card/80 p-4 text-sm ${scenario === s.id ? "border-foreground/40 bg-muted" : "border-border"}`}>
                <input type="radio" className="sr-only" checked={scenario === s.id} onChange={() => setScenario(s.id)} />
                <span className="font-semibold">{s.title}</span>
                <span className="mt-2 block text-xs leading-5 text-muted-foreground">{s.flow}</span>
              </label>
            ))}
          </div>
        </fieldset>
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
        <h2 className="text-sm font-semibold">Plan preview</h2>
        {!plan && <p className="mt-3 text-sm text-muted-foreground">The Planner runs first. Approve the plan to start Coder → Tester → Reviewer → Evaluation.</p>}
        {plan && (
          <div className="mt-3 space-y-3 text-sm">
            {plan.demo_simulated ? <Badge tone="demo">DEMO / SIMULATED plan</Badge> : <Badge tone="ok">Live planner</Badge>}
            <p className="font-medium">{String(plan.project_goal || "")}</p>
            <ul className="list-disc pl-4 text-muted-foreground">
              {((plan.tasks as Array<{ title?: string }>) || []).map((t, i) => (
                <li key={i}>{t.title}</li>
              ))}
            </ul>
            <div className="flex gap-2">
              <Button onClick={() => void approve()} disabled={busy}>Approve plan & execute</Button>
              <Button variant="outline" onClick={() => setPlan(null)}>Modify request</Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
