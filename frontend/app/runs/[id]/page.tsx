"use client";

import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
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
import { CoderWorkersPanel, normalizeCoderWorkerSummary, type CoderWorkerSummary } from "@/components/coder-workers-panel";
import type { AgentEvent, Evaluation, WorkflowRun } from "@/types";
import { RunProgress } from "@/components/run-progress";
import {
  agentPipelineStates,
  filesExpected,
  friendlyFilesError,
  isAwaitingPlanApproval,
} from "@/lib/workflow-visual";
import { displayedOperation, shouldPollRun } from "@/lib/run-progress";

const AGENTS = ["planner", "coder", "tester", "reviewer"] as const;
const WORKSPACE_TABS = ["code", "workflow", "terminal", "eval"] as const;

function workspaceTabLabel(tab: (typeof WORKSPACE_TABS)[number]) {
  if (tab === "code") return "Files / editor";
  if (tab === "eval") return "Evaluation";
  return tab === "workflow" ? "Workflow" : "Terminal";
}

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
  const [run, setRun] = useState<WorkflowRun | null>(null);
  const terminal = ["completed", "failed", "cancelled", "timed_out", "interrupted"].includes(run?.status || "");
  const pollActive = !run || shouldPollRun(run.status, run.phase);
  const [pollHealthy, setPollHealthy] = useState(true);
  const [storedEvents, setStoredEvents] = useState<AgentEvent[]>([]);
  const [outputs, setOutputs] = useState<Record<string, Record<string, unknown>>>({});
  const [coderSummary, setCoderSummary] = useState<CoderWorkerSummary | null>(null);
  const [evals, setEvals] = useState<Evaluation[]>([]);
  const [log, setLog] = useState("");
  const [files, setFiles] = useState<{ path: string; type: string; size: number }[]>([]);
  const [openFile, setOpenFile] = useState<string>();
  const [fileBody, setFileBody] = useState("");
  const [tab, setTab] = useState<"code" | "workflow" | "terminal" | "eval">("workflow");
  const [error, setError] = useState<string | null>(null);
  const [navOpen, setNavOpen] = useState(false);
  const [plan, setPlan] = useState<Record<string, unknown> | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const seenStatus = useRef<string | null>(null);
  const refreshRef = useRef<() => Promise<void>>(async () => {});
  const { events, connected, reconnects } = useWorkflowStream(id, {
    active: !terminal,
    onReconnect: () => {
      void refreshRef.current();
    },
  });

  useEffect(() => {
    let timer = 0;
    let cancelled = false;
    async function load() {
      try {
        const r = await api.workflow.get(id);
        if (cancelled) return;
        setPollHealthy(true);
        setRun((current) => {
          if (!current) return r;
          const currentTerminal = ["completed", "failed", "cancelled", "timed_out", "interrupted"].includes(current.status || "");
          const incomingTerminal = ["completed", "failed", "cancelled", "timed_out", "interrupted"].includes(r.status || "");
          const currentAttempt = Number(current.stage_attempt || 0);
          const incomingAttempt = Number(r.stage_attempt || 0);
          if (currentTerminal && !incomingTerminal && incomingAttempt <= currentAttempt && current.phase !== "REEXECUTING") {
            return current;
          }
          return r;
        });
        if (seenStatus.current && r.status && r.status !== seenStatus.current && ["cancelled", "failed", "timed_out", "interrupted", "completed"].includes(r.status)) {
          if (r.status === "cancelled") toast.message("Workflow cancelled. Saved work is preserved.");
          if (r.status === "failed") toast.error(r.error_message || "The workflow failed. Open diagnostics to see why.");
          if (r.status === "timed_out") toast.error(r.latest_diagnostic || "The workflow timed out. Saved files were kept.");
          if (r.status === "interrupted") toast.message(r.latest_diagnostic || "The workflow was interrupted. You can resume it when that action is available.");
          if (r.status === "completed") toast.success("Workflow completed.");
        }
        seenStatus.current = r.status;
        if (!shouldPollRun(r.status, r.phase)) window.clearInterval(timer);
        const o = await api.workflow.outputs(id);
        const map: Record<string, Record<string, unknown>> = {};
        for (const item of o.outputs) map[item.agent] = item.output;
        setOutputs(map);
        const rawSummary =
          o.coder_worker_summary ||
          (map.coder?.worker_summary as Record<string, unknown> | undefined) ||
          null;
        setCoderSummary(normalizeCoderWorkerSummary(rawSummary));
        const tester = [...o.outputs].reverse().find((x) => x.agent === "tester");
        const testerOutput = tester?.output as { log?: string; cause?: string } | undefined;
        const traceback = String(testerOutput?.log || "");
        const cause = String(testerOutput?.cause || "").trim();
        setLog(cause && traceback ? `${cause}\n\n${traceback}` : cause || traceback);
        setEvals(await api.evaluation(id));
        setStoredEvents(await api.workflow.events(id));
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
        if (cancelled) return;
        setPollHealthy(false);
        setError(e instanceof Error ? e.message : "Failed to load run");
      }
    }
    refreshRef.current = load;
    void load();
    if (pollActive) {
      timer = window.setInterval(() => {
        void load();
      }, 3000);
    }
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [id, pollActive]);

  useEffect(() => {
    if (!run || !openFile) return;
    api.projects.fileContent(run.project_id, openFile).then((f) => setFileBody(f.content)).catch(() => setFileBody(""));
  }, [openFile, run]);

  const timeline = useMemo(() => {
    const stored = storedEvents.map((event) => ({
      event: event.event,
      agent: event.agent,
      status: event.status,
      timestamp: event.timestamp,
      payload: event.payload || undefined,
    }));
    const seen = new Set(stored.map((event) => `${event.event}|${event.timestamp}|${event.agent}`));
    const live = events.filter((event) => !seen.has(`${event.event}|${event.timestamp}|${event.agent}`));
    return [...stored, ...live];
  }, [storedEvents, events]);
  const active = useMemo(() => timeline.filter((e) => e.status === "RUNNING").at(-1)?.agent, [timeline]);
  const pipeline = agentPipelineStates(run?.phase, run?.status, timeline);
  const memEvent = [...timeline].reverse().find((e) => e.event === "memory_retrieved" && e.status === "COMPLETED");
  const awaiting = isAwaitingPlanApproval(run?.phase, run?.status);
  const plannedApis = (plan?.apis as Array<{ method?: string; path?: string }>) || [];
  const successFlags = (run?.final_output?.success_flags || {}) as Record<string, boolean>;
  const previewError = typeof run?.final_output?.preview_error === "string" ? run.final_output.preview_error : "";
  const canRetryPreview = Boolean(successFlags.generation_complete && successFlags.evaluation_passed && successFlags.preview_healthy === false);
  const latestEval = evals.at(-1);
  const stoppedByCoder = (run?.error_message || "").trim().toLowerCase().startsWith("coder failed");
  const evaluationFailure = latestEval?.status === "FAIL" && !stoppedByCoder ? (latestEval.failures || []).join("; ") : "";

  function onTabKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const current = WORKSPACE_TABS.indexOf(tab);
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft" && event.key !== "Home" && event.key !== "End") return;
    event.preventDefault();
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? WORKSPACE_TABS.length - 1
          : (current + (event.key === "ArrowRight" ? 1 : -1) + WORKSPACE_TABS.length) % WORKSPACE_TABS.length;
    const selected = WORKSPACE_TABS[next];
    setTab(selected);
    document.getElementById(`run-tab-${selected}`)?.focus();
  }

  return (
    <div className="flex w-full min-w-0 flex-col xl:flex-row">
      <div className="flex min-w-0 flex-1 flex-col lg:flex-row">
      <button
        type="button"
        className="border-b border-border px-3 py-2 text-left text-xs lg:hidden"
        aria-expanded={navOpen}
        aria-controls="run-agents"
        onClick={() => setNavOpen((v) => !v)}
      >
        Agents & navigation
      </button>
      <aside
        id="run-agents"
        className={`${navOpen ? "block" : "hidden"} w-full border-b border-border/60 bg-card/55 backdrop-blur-md lg:sticky lg:top-14 lg:block lg:max-h-[calc(100dvh-7rem)] lg:w-56 lg:shrink-0 lg:self-start lg:overflow-y-auto lg:border-b-0 lg:border-r xl:w-64`}
      >
        <div className="border-b border-border/60 px-3 py-3">
          <p className="text-[11px] uppercase tracking-wider text-muted-foreground">Agents</p>
          <p className="mt-1 font-mono text-[10px] text-muted-foreground">{id.slice(0, 8)}</p>
        </div>
        <ul className="space-y-1 p-2 text-sm">
          {AGENTS.map((name) => {
            const st = agentState(timeline, name);
            const visual = pipeline[name];
            return (
              <li key={name} className={`rounded-lg border border-border/60 px-3 py-2 ${active === name ? "border-[#c87046]/70 bg-muted/70" : ""}`}>
                <div className="flex items-center justify-between">
                  <span className="capitalize">{name}</span>
                  <Badge tone={visual === "COMPLETED" || st.status === "PASS" ? "ok" : visual === "FAILED" || st.status === "FAIL" ? "bad" : visual === "RUNNING" ? "warn" : "neutral"}>
                    {visual}
                  </Badge>
                </div>
                <p className="mt-1 text-[11px] text-muted-foreground">{visual === "RUNNING" ? "In progress" : visual === "WAITING" || visual === "IDLE" ? "Waiting for this stage" : visual === "COMPLETED" ? "Completed" : visual === "FAILED" ? "Failed" : st.task}</p>
                <p className="text-[10px] text-muted-foreground">Repair iteration {run?.iteration_count ?? 0} of {run?.max_iterations ?? 0}</p>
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

      <section className="min-w-0 flex-1 pb-24">
        <div className="flex flex-wrap items-center gap-2 border-b border-border/60 bg-card/40 px-3 py-2 backdrop-blur-md">
          <Badge>
            {terminal
              ? "finished"
              : connected
                ? "stream live"
                : pollHealthy && reconnects === 0
                  ? "syncing"
                  : "reconnecting"}
          </Badge>
          {run && (
            <Badge tone={run.iteration_count > run.max_iterations ? "bad" : "neutral"}>
              Repair iteration {run.iteration_count} of {run.max_iterations}
              {run.iteration_count > run.max_iterations ? " (limit exceeded)" : ""}
            </Badge>
          )}
          <Button
            variant="outline"
            size="sm"
            disabled={busyAction === "cancel" || ["completed", "failed", "cancelled", "timed_out", "interrupted"].includes(run?.status || "")}
            onClick={async () => {
              setBusyAction("cancel");
              try {
                const result = await api.workflow.cancel(id);
                setRun((current) =>
                  current
                    ? {
                        ...current,
                        status: result.status || current.status,
                        phase: result.phase || current.phase,
                        cancel_requested: true,
                        cancellation_state: result.cancellation_state,
                        latest_diagnostic: result.latest_diagnostic || current.latest_diagnostic,
                      }
                    : current,
                );
                toast.message(
                  result.cancellation_state === "in_progress"
                    ? "Cancellation requested. The current step is stopping."
                    : result.cancellation_state === "cancelled"
                      ? "Workflow cancelled. Saved work is preserved."
                      : result.latest_diagnostic || "Cancellation was recorded.",
                );
              } catch (e) {
                const msg = e instanceof Error ? e.message : "Cancel failed";
                setError(msg);
                toast.error(msg);
              } finally {
                setBusyAction(null);
              }
            }}
          >
            {run?.phase === "CANCELLING" ? "Cancelling…" : "Cancel"}
          </Button>
          {run && ["failed", "timed_out"].includes(run.status) && (
            <Button
              variant="outline"
              size="sm"
              disabled={busyAction === "retry"}
              onClick={async () => {
                setBusyAction("retry");
                try {
                  const next = await api.workflow.retry(id);
                  setRun(next);
                  toast.message("Retry started from the saved project.");
                } catch (e) {
                  toast.error(e instanceof Error ? e.message : "Retry is not available for this run.");
                } finally {
                  setBusyAction(null);
                }
              }}
            >
              Retry failed stage
            </Button>
          )}
          {run?.status === "interrupted" && (
            <Button
              variant="outline"
              size="sm"
              disabled={busyAction === "resume"}
              onClick={async () => {
                setBusyAction("resume");
                try {
                  const next = await api.workflow.resume(id);
                  setRun(next);
                  toast.message("Resume started from the saved project.");
                } catch (e) {
                  toast.error(e instanceof Error ? e.message : "Resume is not available.");
                } finally {
                  setBusyAction(null);
                }
              }}
            >
              Resume workflow
            </Button>
          )}
          {run?.status === "cancelled" && (
            <p className="text-xs text-muted-foreground">Retry is unavailable because this run was cancelled. Continue the project to start a new iteration.</p>
          )}
          {run?.status === "completed" && evals.at(-1)?.status === "PASS" && (
            <Button asChild size="sm" variant="outline">
              <a href={api.workflow.artifactUrl(id)}>Download ZIP</a>
            </Button>
          )}
        </div>
        <RunProgress
          phase={run?.phase}
          status={run?.status}
          events={timeline}
          iteration={run?.iteration_count || 0}
          error={run && ["failed", "timed_out", "interrupted"].includes(run.status) ? run.error_message : null}
          startedAt={run?.last_progress_at || run?.updated_at || run?.started_at}
          operation={displayedOperation(run?.current_operation, run?.error_message)}
          diagnostic={run?.latest_diagnostic}
        />
        <CoderWorkersPanel summary={coderSummary} />
        {error && <p className="break-words px-3 py-2 text-sm text-destructive">{error}</p>}
        {run && (["failed", "timed_out", "interrupted"].includes(run.status) || run.phase?.includes("FAIL")) && (
          <FailureDiagnosis runId={id} />
        )}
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
            <PlanApprovalOverlay runId={id} plan={plan} />
          </div>
        )}
        <div
          className="sticky top-14 z-30 flex gap-1 overflow-x-auto border-y border-border/60 bg-background/95 px-2 py-1 text-xs backdrop-blur-md"
          role="tablist"
          aria-label="Run workspace"
          onKeyDown={onTabKeyDown}
        >
          {WORKSPACE_TABS.map((t) => (
            <button
              key={t}
              id={`run-tab-${t}`}
              type="button"
              role="tab"
              aria-selected={tab === t}
              aria-controls={`run-panel-${t}`}
              tabIndex={tab === t ? 0 : -1}
              className={`shrink-0 rounded-md px-2 py-1 capitalize ${tab === t ? "bg-muted font-medium text-foreground" : "text-muted-foreground"}`}
              onClick={() => setTab(t)}
            >
              {workspaceTabLabel(t)}
            </button>
          ))}
        </div>
        <div id={`run-panel-${tab}`} role="tabpanel" aria-labelledby={`run-tab-${tab}`} className="min-w-0 bg-card/30 backdrop-blur-sm">
          {tab === "code" && (
            filesExpected(run?.phase, run?.status) ? (
              <div className="grid h-[min(70dvh,36rem)] min-h-[22rem] min-w-0 grid-cols-1 grid-rows-[minmax(8rem,32%)_minmax(0,1fr)] md:grid-cols-[minmax(0,12.5rem)_minmax(0,1fr)] md:grid-rows-1">
                <FileExplorer files={files} active={openFile} onOpen={setOpenFile} />
                <CodeViewer path={openFile} content={fileBody} />
              </div>
            ) : (
              <p className="p-4 text-sm text-muted-foreground">Generated files appear after the plan is approved and the Coder writes the workspace.</p>
            )
          )}
          {tab === "workflow" && (
            <ol className="space-y-2 p-4 text-sm">
              {["REQUEST", "MEMORY", "PLANNER", "CODER", "TESTER", "REVIEWER", "EVALUATION", "PREVIEW"].map((step) => (
                <li key={step} className={`rounded-lg border px-3 py-2 ${active?.toUpperCase() === step || (step === "EVALUATION" && active === "evaluation") ? "border-[#c87046]/50 bg-muted/70" : "border-border/60"}`}>
                  {step}
                </li>
              ))}
              {timeline.filter((e) => e.event === "feedback_generated").map((e, i) => (
                <li key={i} className="rounded-lg border border-amber-700/40 px-3 py-2 text-xs">
                  Evaluation FAILED → Feedback generated → {(e.payload as { reexecution_target?: string } | undefined)?.reexecution_target} re-execution
                </li>
              ))}
            </ol>
          )}
          {tab === "terminal" && (
            <pre className="max-h-[min(70dvh,36rem)] min-h-[16rem] overflow-auto whitespace-pre-wrap break-words bg-black/80 p-4 font-mono text-[11px] text-emerald-300">
              {log
                ? `$ python -m pytest tests -q\n\n${log}`
                : pipeline.tester === "WAITING" || pipeline.tester === "IDLE"
                  ? "Tester has not executed yet. pytest output appears only after the Tester stage runs."
                  : "No execution log yet. Tester output appears only after pytest actually runs."}
            </pre>
          )}
          {tab === "eval" && (
            <div className="space-y-2 p-4 text-sm">
              {evals.length === 0 && <p className="text-muted-foreground">No evaluation stored yet.</p>}
              {evals.map((ev) => (
                <div key={ev.id} className="rounded-lg border border-border/60 p-3">
                  <div className="flex justify-between gap-2">
                    <span>Iteration {ev.iteration}</span>
                    <Badge tone={ev.status === "PASS" ? "ok" : "bad"}>{ev.status}</Badge>
                  </div>
                  <p className="text-xs text-muted-foreground">Score: {ev.score === null ? "Not measured" : ev.score}</p>
                  {(ev.criteria || []).map((c) => (
                    <p key={String(c.name)} className="mt-1 break-words text-xs">
                      {String(c.name)}: {c.passed ? "PASS" : c.score === null ? "NOT MEASURED" : "FAIL"}
                    </p>
                  ))}
                  {ev.failures?.length > 0 && <p className="mt-1 break-words text-xs">{ev.failures.join("; ")}</p>}
                  {ev.feedback?.length > 0 && <p className="mt-1 break-words text-xs text-muted-foreground">{ev.feedback.join("; ")}</p>}
                </div>
              ))}
              {outputs.reviewer && <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-muted/80 p-3 text-[11px]">{JSON.stringify(outputs.reviewer, null, 2).slice(0, 2000)}</pre>}
            </div>
          )}
        </div>
      </section>
      </div>

      <div className="hidden w-[min(100%,380px)] shrink-0 xl:sticky xl:top-14 xl:block xl:h-[calc(100dvh-7rem)] xl:self-start xl:overflow-y-auto">
        {run && (
          <LivePreviewPanel projectId={run.project_id} phase={run.phase} status={run.status} plannedApis={plannedApis} previewError={previewError} canRetry={canRetryPreview} evaluationFailure={evaluationFailure} />
        )}
      </div>
      <div className="border-t border-border xl:hidden">
        {run && (
          <div className="h-[min(70dvh,28rem)] min-h-[20rem]">
            <LivePreviewPanel projectId={run.project_id} phase={run.phase} status={run.status} plannedApis={plannedApis} previewError={previewError} canRetry={canRetryPreview} evaluationFailure={evaluationFailure} />
          </div>
        )}
      </div>
    </div>
  );
}
