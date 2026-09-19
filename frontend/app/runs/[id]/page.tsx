"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";
import { useWorkflowStream } from "@/hooks/useWorkflowStream";
import { AgentCards } from "@/components/workflow/agent-cards";
import { WorkflowGraph } from "@/components/workflow/workflow-graph";
import { Badge, Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import type { Evaluation, WorkflowRun } from "@/types";

export default function RunDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const { events, connected } = useWorkflowStream(id);
  const [run, setRun] = useState<WorkflowRun | null>(null);
  const [outputs, setOutputs] = useState<Record<string, unknown>>({});
  const [evals, setEvals] = useState<Evaluation[]>([]);
  const [log, setLog] = useState("");
  const [files, setFiles] = useState<{ path: string; type: string }[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let t: ReturnType<typeof setInterval>;
    async function load() {
      try {
        const r = await api.workflow.get(id);
        setRun(r);
        const o = await api.workflow.outputs(id);
        const map: Record<string, unknown> = {};
        for (const item of o.outputs) map[item.agent] = item.output;
        setOutputs(map);
        const tester = [...o.outputs].reverse().find((x) => x.agent === "tester");
        setLog(String((tester?.output as { log?: string } | undefined)?.log || ""));
        setEvals(await api.evaluation(id));
        setFiles((await api.projects.files(r.project_id)).files);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to load run");
      }
    }
    void load();
    t = setInterval(load, 2500);
    return () => clearInterval(t);
  }, [id]);

  const active = useMemo(() => events.filter((e) => e.status === "RUNNING").at(-1)?.agent, [events]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Live agent workspace</h1>
          <p className="font-mono text-xs text-muted-foreground">{id}</p>
        </div>
        <div className="flex items-center gap-2">
          {run?.demo_mode || run?.demo_scenario ? <Badge tone="demo">DEMO / SIMULATED</Badge> : <Badge tone="ok">REAL RUN</Badge>}
          {run?.demo_scenario ? <Badge>{run.demo_scenario.replaceAll("_", " ")}</Badge> : null}
          {run && (
            <Badge tone="neutral">
              Iteration {run.iteration_count}/{run.max_iterations}
            </Badge>
          )}
          <Badge tone={connected ? "ok" : "neutral"}>{connected ? "stream live" : "stream idle"}</Badge>
          <Button variant="outline" size="sm" onClick={() => api.workflow.cancel(id)}>
            Cancel
          </Button>
          {run?.status === "completed" && evals.at(-1)?.status === "PASS" && files.some((f) => f.type === "file") && (
            <Button asChild size="sm">
              <a href={api.workflow.artifactUrl(id)}>Download project</a>
            </Button>
          )}
        </div>
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
      {run?.error_message && <Card className="border-destructive/40">The run reported: {run.error_message}</Card>}

      {events.filter((e) => e.event === "feedback_generated").map((e, i) => (
        <Card key={`fb-${i}`} className="border-accent/40">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold">Feedback generated</h2>
            <Badge tone={(e.payload as { demo_simulated?: boolean } | undefined)?.demo_simulated ? "demo" : "neutral"}>
              {(e.payload as { demo_simulated?: boolean } | undefined)?.demo_simulated ? "DEMO / SIMULATED" : "Feedback"}
            </Badge>
            <Badge>Iteration {e.iteration ?? i + 1}</Badge>
          </div>
          <p className="mt-2 text-sm">{String((e.payload as { reason?: string } | undefined)?.reason || (e.payload as { summary?: string } | undefined)?.summary || "Evaluation failed; re-entering LangGraph.")}</p>
        </Card>
      ))}

      <AgentCards events={events} outputs={outputs} />
      <WorkflowGraph events={events} />

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold">Execution log</h2>
          <pre className="mt-3 max-h-72 overflow-auto rounded-lg bg-black p-3 font-mono text-[11px] text-emerald-300">
            {log ? `$ python -m pytest tests -q\n\n${log}` : "No execution log yet. Tester output appears only after pytest actually runs."}
          </pre>
        </Card>
        <Card>
          <h2 className="text-sm font-semibold">Evaluation iterations</h2>
          {evals.length === 0 && <p className="mt-2 text-sm text-muted-foreground">Pending — no evaluation stored yet.</p>}
          <ul className="mt-3 space-y-2 text-sm">
            {evals.map((ev) => (
              <li key={ev.id} className="rounded-lg border border-border p-3">
                <div className="flex justify-between">
                  <span>Iteration {ev.iteration}</span>
                  <Badge tone={ev.status === "PASS" ? "ok" : "bad"}>{ev.status}</Badge>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">Score: {ev.score === null ? "Not measured" : ev.score}</p>
                {ev.demo_simulated && <Badge tone="demo">SIMULATED</Badge>}
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <Card>
        <h2 className="text-sm font-semibold">Generated files</h2>
        {files.filter((f) => f.type === "file").length === 0 && (
          <p className="mt-2 text-sm text-muted-foreground">No files exist on disk yet. A project is not claimed as created until the Coder writes into generated_projects/.</p>
        )}
        <ul className="mt-3 columns-2 gap-4 font-mono text-xs">
          {files.filter((f) => f.type === "file").map((f) => (
            <li key={f.path}>{f.path}</li>
          ))}
        </ul>
        {run && (
          <Button asChild className="mt-4" size="sm" variant="outline">
            <a href={`/files/${run.project_id}`}>Open file explorer</a>
          </Button>
        )}
      </Card>

      <Card>
        <h2 className="mb-3 text-sm font-semibold">Event timeline</h2>
        <ol className="max-h-80 space-y-2 overflow-auto text-xs">
          {events.map((e, i) => (
            <li key={`${e.event}-${i}`} className="flex gap-3 border-l-2 border-border pl-3">
              <span className="w-40 shrink-0 font-mono text-muted-foreground">{e.timestamp ? new Date(e.timestamp).toLocaleTimeString() : ""}</span>
              <span className="font-medium">{e.event}</span>
              <span className="text-muted-foreground">{e.agent}</span>
            </li>
          ))}
        </ol>
      </Card>
      {active && <p className="sr-only">Active agent {active}</p>}
    </div>
  );
}
