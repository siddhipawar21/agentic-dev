"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useWorkflowStream } from "@/hooks/useWorkflowStream";
import { Badge } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { FileExplorer, CodeViewer } from "@/components/file-explorer";
import { LivePreviewPanel } from "@/components/live-preview";
import { PlanApprovalOverlay } from "@/components/plan-approval";
import { FailureDiagnosis } from "@/components/failure-diagnosis";
import type { Evaluation, WorkflowRun } from "@/types";
import {
  agentPipelineStates,
  filesExpected,
  friendlyFilesError,
  isAwaitingPlanApproval,
} from "@/lib/workflow-visual";

const AGENTS = ["planner", "coder", "tester", "reviewer"] as const;

function agentState(events: { agent?: string; event?: string; status?: string; timestamp?: string }[], name: string) {
  const related = events.filter((e) => e.agent === name);
  const last = related.at(-1);
  const started = related.find((e) => e.status === "RUNNING");
  const ended = [...related].reverse().find((e) => e.status === "COMPLETED" || e.status === "FAILED" || e.status === "PASS" || e.status === "FAIL");
  return {
    status: last?.status || "IDLE",
    task: last?.event || "waiting",
    start: started?.timestamp,
    end: ended?.timestamp,
  };
}

export default function RunDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const { events, connected } = useWorkflowStream(id);
  const [run, setRun] = useState<WorkflowRun | null>(null);
  const [outputs, setOutputs] = useState<Record<string, Record<string, unknown>>>({});
  const [evals, setEvals] = useState<Evaluation[]>([]);
  const [log, setLog] = useState("");
  const [files, setFiles] = useState<{ path: string; type: string; size: number }[]>([]);
  const [openFile, setOpenFile] = useState<string>();
  const [fileBody, setFileBody] = useState("");
  const [tab, setTab] = useState<"code" | "workflow" | "terminal" | "eval">("workflow");
  const [error, setError] = useState<string | null>(null);
  const [navOpen, setNavOpen] = useState(false);
  const [plan, setPlan] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    async function load() {
      try {
        const r = await api.workflow.get(id);
        setRun(r);
        const o = await api.workflow.outputs(id);
        const map: Record<string, Record<string, unknown>> = {};
        for (const item of o.outputs) map[item.agent] = item.output;
        setOutputs(map);
        const tester = [...o.outputs].reverse().find((x) => x.agent === "tester");
        setLog(String((tester?.output as { log?: string } | undefined)?.log || ""));
        setEvals(await api.evaluation(id));
        if (isAwaitingPlanApproval(r.phase, r.status) || r.plan) {
          try {
            const preview = await api.workflow.getPlan(id);
            setPlan(preview.plan || r.plan || null);
          } catch {
            setPlan(r.plan || null);
          }
        }
        if (filesExpected(r.phase, r.status)) {
          try {
            setFiles((await api.projects.files(r.project_id)).files);
            setError(null);
          } catch (e) {
            setFiles([]);
            setError(friendlyFilesError(e instanceof Error ? e.message : "Failed to load files", r.phase, r.status));
          }
        } else {
          setFiles([]);
          setError(null);
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to load run");
      }
    }
    void load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [id]);

  useEffect(() => {
    if (!run || !openFile) return;
    api.projects.fileContent(run.project_id, openFile).then((f) => setFileBody(f.content)).catch(() => setFileBody(""));
  }, [openFile, run]);

  const active = useMemo(() => events.filter((e) => e.status === "RUNNING").at(-1)?.agent, [events]);
  const pipeline = agentPipelineStates(run?.phase, run?.status);
  const memEvent = [...events].reverse().find((e) => e.event === "memory_retrieved" && e.status === "COMPLETED");
  const awaiting = isAwaitingPlanApproval(run?.phase, run?.status);
  const plannedApis = (plan?.apis as Array<{ method?: string; path?: string }>) || [];

  return (
    <div className="flex h-full min-h-0 flex-col md:flex-row">
      <button type="button" className="border-b border-border px-3 py-2 text-left text-xs md:hidden" onClick={() => setNavOpen((v) => !v)}>
        Agents & navigation
      </button>
      <aside className={`${navOpen ? "block" : "hidden"} w-full shrink-0 border-r border-border/60 bg-card/55 backdrop-blur-md md:block md:w-56 lg:w-64`}>
        <div className="border-b border-border/60 px-3 py-3">
          <p className="text-[11px] uppercase tracking-wider text-muted-foreground">Agents</p>
          <p className="mt-1 font-mono text-[10px] text-muted-foreground">{id.slice(0, 8)}</p>
        </div>
        <ul className="space-y-1 p-2 text-sm">
          {AGENTS.map((name) => {
            const st = agentState(events, name);
            const visual = pipeline[name];
            return (
              <li key={name} className={`rounded-lg border border-border/60 px-3 py-2 ${active === name ? "border-[#c87046]/70 bg-muted/70" : ""}`}>
                <div className="flex items-center justify-between">
                  <span className="capitalize">{name}</span>
                  <Badge tone={visual === "COMPLETED" || st.status === "PASS" ? "ok" : visual === "FAILED" || st.status === "FAIL" ? "bad" : visual === "RUNNING" ? "warn" : "neutral"}>
                    {visual}
                  </Badge>
                </div>
                <p className="mt-1 text-[11px] text-muted-foreground">{st.task}</p>
                <p className="text-[10px] text-muted-foreground">iter {run?.iteration_count ?? 0}</p>
              </li>
            );
          })}
          <li className="rounded-lg border border-border/60 px-3 py-2">
            <div className="flex items-center justify-between">
              <span>Evaluation</span>
              <Badge tone={pipeline.evaluation === "COMPLETED" ? "ok" : pipeline.evaluation === "FAILED" ? "bad" : "neutral"}>{pipeline.evaluation}</Badge>
            </div>
          </li>
        </ul>
        <div className="space-y-2 border-t border-border/60 p-3 text-xs">
          <Link className="block text-muted-foreground hover:text-foreground" href="/memory">Memory</Link>
          <Link className="block text-muted-foreground hover:text-foreground" href={`/evaluations/${id}`}>Evaluation</Link>
          {run && <Link className="block text-muted-foreground hover:text-foreground" href={`/projects/${run.project_id}`}>Project history</Link>}
        </div>
      </aside>

      <section className="flex min-w-0 flex-1 flex-col">
        <div className="flex flex-wrap items-center gap-2 border-b border-border/60 bg-card/40 px-3 py-2 backdrop-blur-md">
          {["REQUEST", "MEMORY", "PLAN", "APPROVAL", "CODE", "TEST", "REVIEW", "EVALUATION", "PREVIEW"].map((step, i) => (
            <span key={step} className="flex items-center gap-2 text-[11px] text-muted-foreground">
              <span className="rounded border border-border/70 px-1.5 py-0.5">{step}</span>
              {i < 8 && <span>→</span>}
            </span>
          ))}
          {run?.demo_mode || run?.demo_scenario ? <Badge tone="demo">INTERNAL TEST SCENARIO</Badge> : null}
          <Badge>{connected ? "stream live" : "stream idle"}</Badge>
          {run && <Badge tone="neutral">Iteration {run.iteration_count}/{run.max_iterations}</Badge>}
          <Button
            variant="outline"
            size="sm"
            onClick={async () => {
              try {
                await api.workflow.cancel(id);
                toast.success("Run cancelled");
              } catch (e) {
                const msg = e instanceof Error ? e.message : "Cancel failed";
                setError(msg);
                toast.error(msg);
              }
            }}
          >
            Cancel
          </Button>
          {run?.status === "completed" && evals.at(-1)?.status === "PASS" && (
            <Button asChild size="sm" variant="outline">
              <a href={api.workflow.artifactUrl(id)}>Download ZIP</a>
            </Button>
          )}
        </div>
        {error && <p className="px-3 text-sm text-destructive">{error}</p>}
        {run && (run.status === "failed" || run.phase?.includes("FAIL")) && <FailureDiagnosis runId={id} />}
        {memEvent && (
          <div className="border-b border-border/60 bg-muted/30 px-3 py-2 text-xs">
            <p className="font-semibold">Memory retrieved</p>
            <p className="text-muted-foreground">
              SQLite: {(memEvent.payload as { counts?: { episodic?: number } } | undefined)?.counts?.episodic ?? "—"} episodic events.
              ChromaDB: {(memEvent.payload as { counts?: { semantic?: number } } | undefined)?.counts?.semantic ?? "—"} semantic matches.
            </p>
          </div>
        )}
        {awaiting && (
          <div className="p-4">
            <PlanApprovalOverlay runId={id} plan={plan} demo={Boolean(run?.demo_mode)} />
          </div>
        )}
        <div className="flex gap-1 border-b border-border/60 px-2 py-1 text-xs">
          {(["code", "workflow", "terminal", "eval"] as const).map((t) => (
            <button key={t} type="button" className={`rounded-md px-2 py-1 ${tab === t ? "bg-muted" : "text-muted-foreground"}`} onClick={() => setTab(t)}>
              {t === "code" ? "Files / editor" : t === "eval" ? "Evaluation" : t}
            </button>
          ))}
        </div>
        <div className="min-h-0 flex-1 overflow-hidden bg-card/30 backdrop-blur-sm">
          {tab === "code" && (
            filesExpected(run?.phase, run?.status) ? (
              <div className="grid h-full min-h-0 grid-cols-1 md:grid-cols-[200px_1fr]">
                <FileExplorer files={files} active={openFile} onOpen={setOpenFile} />
                <CodeViewer path={openFile} content={fileBody} />
              </div>
            ) : (
              <p className="p-4 text-sm text-muted-foreground">Generated files appear after the plan is approved and the Coder writes the workspace.</p>
            )
          )}
          {tab === "workflow" && (
            <ol className="h-full space-y-2 overflow-auto p-4 text-sm">
              {["REQUEST", "MEMORY", "PLANNER", "CODER", "TESTER", "REVIEWER", "EVALUATION", "PREVIEW"].map((step) => (
                <li key={step} className={`rounded-lg border px-3 py-2 ${active?.toUpperCase() === step || (step === "EVALUATION" && active === "evaluation") ? "border-[#c87046]/50 bg-muted/70" : "border-border/60"}`}>
                  {step}
                </li>
              ))}
              {events.filter((e) => e.event === "feedback_generated").map((e, i) => (
                <li key={i} className="rounded-lg border border-amber-700/40 px-3 py-2 text-xs">
                  Evaluation FAILED → Feedback generated → {(e.payload as { reexecution_target?: string } | undefined)?.reexecution_target} re-execution
                </li>
              ))}
            </ol>
          )}
          {tab === "terminal" && (
            <pre className="h-full overflow-auto bg-black/80 p-4 font-mono text-[11px] text-emerald-300">
              {log
                ? `$ python -m pytest tests -q\n\n${log}`
                : pipeline.tester === "WAITING" || pipeline.tester === "IDLE"
                  ? "Tester has not executed yet. pytest output appears only after the Tester stage runs."
                  : "No execution log yet. Tester output appears only after pytest actually runs."}
            </pre>
          )}
          {tab === "eval" && (
            <div className="h-full space-y-2 overflow-auto p-4 text-sm">
              {evals.length === 0 && <p className="text-muted-foreground">No evaluation stored yet.</p>}
              {evals.map((ev) => (
                <div key={ev.id} className="rounded-lg border border-border/60 p-3">
                  <div className="flex justify-between">
                    <span>Iteration {ev.iteration}</span>
                    <Badge tone={ev.status === "PASS" ? "ok" : "bad"}>{ev.status}</Badge>
                  </div>
                  <p className="text-xs text-muted-foreground">Score: {ev.score === null ? "Not measured" : ev.score}</p>
                  {(ev.criteria || []).map((c) => (
                    <p key={String(c.name)} className="mt-1 text-xs">
                      {String(c.name)}: {c.passed ? "PASS" : c.score === null ? "NOT MEASURED" : "FAIL"}
                    </p>
                  ))}
                  {ev.failures?.length > 0 && <p className="mt-1 text-xs">{ev.failures.join("; ")}</p>}
                  {ev.feedback?.length > 0 && <p className="mt-1 text-xs text-muted-foreground">{ev.feedback.join("; ")}</p>}
                </div>
              ))}
              {outputs.reviewer && <pre className="overflow-auto rounded-lg bg-muted/80 p-3 text-[11px]">{JSON.stringify(outputs.reviewer, null, 2).slice(0, 2000)}</pre>}
            </div>
          )}
        </div>
      </section>

      <div className="hidden h-full w-[min(100%,420px)] shrink-0 lg:block">
        {run && (
          <LivePreviewPanel projectId={run.project_id} phase={run.phase} status={run.status} plannedApis={plannedApis} />
        )}
      </div>
      <div className="border-t border-border lg:hidden">
        {run && (
          <div className="h-[420px]">
            <LivePreviewPanel projectId={run.project_id} phase={run.phase} status={run.status} plannedApis={plannedApis} />
          </div>
        )}
      </div>
    </div>
  );
}
