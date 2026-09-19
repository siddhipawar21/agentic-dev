"use client";

import { FormEvent, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge, Card } from "@/components/ui/card";
import { toast } from "sonner";

const stages = ["Planning", "Coding", "Testing", "Review", "Evaluation"];

type ScenarioId =
  | "successful_run"
  | "test_failure"
  | "reviewer_failure"
  | "evaluation_failure"
  | "memory_retrieval";

const SCENARIOS: {
  id: ScenarioId;
  title: string;
  flow: string;
  request: string;
  name: string;
  maxIterations: number;
}[] = [
  {
    id: "successful_run",
    title: "Successful Run",
    flow: "Planner → Coder → Tester → Reviewer → Evaluation PASS",
    name: "Demo: Successful student records",
    request: "Build a Python module for managing student records with add, get, list, delete, and pytest coverage.",
    maxIterations: 3,
  },
  {
    id: "test_failure",
    title: "Test Failure",
    flow: "Tester FAIL → Evaluation FAIL → Feedback → Coder/Tester re-execution → Tester PASS → Reviewer → Evaluation PASS",
    name: "Demo: Test failure then recovery",
    request: "Build student records with tests. The first coding pass should fail pytest, then recover on re-execution.",
    maxIterations: 3,
  },
  {
    id: "reviewer_failure",
    title: "Reviewer Failure",
    flow: "Tester PASS → Reviewer FAIL → Feedback → Reviewer re-execution → Reviewer PASS → Evaluation",
    name: "Demo: Reviewer failure then recovery",
    request: "Build student records with passing tests, then demonstrate a reviewer rejection and a successful re-review.",
    maxIterations: 3,
  },
  {
    id: "evaluation_failure",
    title: "Evaluation Failure",
    flow: "Reviewer PASS → Evaluation FAIL → Feedback → Coder re-execution → Evaluation PASS",
    name: "Demo: Evaluation failure then recovery",
    request: "Build student records that pass tests and review, then fail evaluation on missing README and recover.",
    maxIterations: 3,
  },
  {
    id: "memory_retrieval",
    title: "Memory Retrieval",
    flow: "Retrieve SQLite + ChromaDB memory → Planner uses it → successful remaining workflow",
    name: "Demo: Memory-grounded development",
    request: "Build student records using prior project memory about StudentStore, pytest, and README requirements.",
    maxIterations: 3,
  },
];

export default function NewProjectPage() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scenario, setScenario] = useState<ScenarioId>("successful_run");
  const selected = useMemo(() => SCENARIOS.find((s) => s.id === scenario) || SCENARIOS[0], [scenario]);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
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

  return (
    <div className="grid gap-8 lg:grid-cols-[1fr_300px]">
      <form className="space-y-4" onSubmit={onSubmit}>
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-2xl font-semibold">New development request</h1>
          <Badge tone="demo">DEMO / SIMULATED</Badge>
        </div>
        <p className="text-sm text-muted-foreground">
          Scenarios run the real LangGraph workflow (Planner, Coder, Tester, Reviewer, evaluation, feedback, re-execution).
          They are labeled demo because the LLM path is simulated; pytest and evaluation still execute.
        </p>

        <fieldset>
          <legend className="text-sm font-medium">Demo scenario</legend>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            {SCENARIOS.map((s) => (
              <label
                key={s.id}
                className={`cursor-pointer rounded-xl border bg-card/80 p-4 text-sm ${
                  scenario === s.id ? "border-foreground/40 bg-muted" : "border-border"
                }`}
              >
                <input
                  type="radio"
                  name="demo_scenario"
                  value={s.id}
                  checked={scenario === s.id}
                  onChange={() => setScenario(s.id)}
                  className="sr-only"
                />
                <span className="font-semibold">{s.title}</span>
                <span className="mt-2 block text-xs leading-5 text-muted-foreground">{s.flow}</span>
              </label>
            ))}
          </div>
        </fieldset>

        <label className="block text-sm font-medium">
          Project name
          <input
            required
            key={selected.id + "-name"}
            name="name"
            defaultValue={selected.name}
            className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3"
          />
        </label>
        <label className="block text-sm font-medium">
          Description
          <input name="description" defaultValue={selected.title} className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3" />
        </label>
        <label className="block text-sm font-medium">
          Requirements
          <textarea name="requirements" rows={3} className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2" />
        </label>
        <label className="block text-sm font-medium">
          Describe what you want to build…
          <textarea
            required
            key={selected.id + "-req"}
            name="user_request"
            minLength={8}
            rows={8}
            defaultValue={selected.request}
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
          <input
            name="max_iterations"
            type="number"
            min={1}
            max={10}
            key={selected.id + "-iter"}
            defaultValue={selected.maxIterations}
            className="mt-1 h-10 w-32 rounded-lg border border-border bg-background px-3"
          />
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
        <p className="mt-6 text-xs leading-5 text-muted-foreground">
          Selected path: {selected.flow}. Failures emit backend feedback events and re-enter LangGraph until PASS or the
          maximum iteration count.
        </p>
      </Card>
    </div>
  );
}
