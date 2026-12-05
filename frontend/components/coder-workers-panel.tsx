"use client";

import { Badge } from "@/components/ui/card";

export type CoderTaskItem = {
  task_id: string;
  path: string;
  purpose?: string;
  worker_id: string;
  worker_title: string;
  worker_role: string;
  depends_on?: string[];
  required?: boolean;
  status: string;
  ui_state?: string;
  attempts?: number;
  repair_attempts?: number;
  elapsed_ms?: number;
  file_hash?: string;
  validation_status?: string;
  failure_category?: string;
  last_error?: string;
  current_request?: string;
  reused_from_checkpoint?: boolean;
};

export type CoderWorkerCard = {
  worker_id: string;
  title: string;
  role: string;
  assigned_task: string;
  task_id: string;
  status: string;
  ui_state: string;
  current_request?: string;
  elapsed_ms?: number;
  attempts?: number;
  repair_attempts?: number;
};

export type CoderWorkerSummary = {
  stage_deadline_seconds?: number;
  elapsed_seconds?: number;
  remaining_seconds?: number;
  max_workers?: number;
  active_worker_count?: number;
  workers?: CoderWorkerCard[];
  tasks?: CoderTaskItem[];
  completed_files?: string[];
  failed_files?: string[];
  file_hashes?: Record<string, string>;
  repair_attempts?: number;
  checkpoint_status?: string;
  integration_test_status?: string;
  timeout_source?: string;
};

export function mapTaskUiState(status?: string, uiState?: string): string {
  if (uiState && uiState.trim()) return uiState;
  const s = (status || "").toLowerCase();
  if (s === "running") return "Generating";
  if (s === "waiting_for_provider") return "Waiting for provider";
  if (s === "recovering") return "Recovering";
  if (s === "integrating") return "Integrating";
  if (s === "testing") return "Testing";
  if (s === "checkpointing") return "Checkpointing";
  if (s === "completed") return "Completed";
  if (s === "cancelled") return "Cancelled";
  if (s === "failed" || s === "timed_out" || s === "skipped_dependency" || s === "skipped_deadline") return "Failed";
  return "Waiting";
}

export function normalizeCoderWorkerSummary(raw: Record<string, unknown> | null | undefined): CoderWorkerSummary | null {
  if (!raw || typeof raw !== "object") return null;
  const tasks = Array.isArray(raw.tasks) ? (raw.tasks as CoderTaskItem[]) : [];
  const workers = Array.isArray(raw.workers) ? (raw.workers as CoderWorkerCard[]) : [];
  if (tasks.length === 0 && workers.length === 0) return null;
  const activeCount =
    typeof raw.active_worker_count === "number"
      ? raw.active_worker_count
      : tasks.filter((t) => ["running", "waiting_for_provider", "recovering"].includes(t.status)).length;
  return {
    stage_deadline_seconds: Number(raw.stage_deadline_seconds || 180),
    elapsed_seconds: Number(raw.elapsed_seconds || 0),
    remaining_seconds: Number(raw.remaining_seconds ?? 180),
    max_workers: Number(raw.max_workers || 3),
    active_worker_count: activeCount,
    workers: workers.map((w) => ({
      ...w,
      ui_state: mapTaskUiState(w.status, w.ui_state),
    })),
    tasks: tasks.map((t) => ({
      ...t,
      ui_state: mapTaskUiState(t.status, t.ui_state),
    })),
    completed_files: Array.isArray(raw.completed_files) ? (raw.completed_files as string[]) : [],
    failed_files: Array.isArray(raw.failed_files) ? (raw.failed_files as string[]) : [],
    file_hashes: (raw.file_hashes as Record<string, string>) || {},
    repair_attempts: Number(raw.repair_attempts || 0),
    checkpoint_status: String(raw.checkpoint_status || "ready"),
    integration_test_status: String(raw.integration_test_status || "pending"),
    timeout_source: String(raw.timeout_source || ""),
  };
}

function stateTone(state: string): "ok" | "bad" | "warn" | "neutral" {
  const lower = state.toLowerCase();
  if (lower === "completed" || lower === "passed" || lower === "saved" || lower === "verified") return "ok";
  if (lower === "failed" || lower === "timed_out") return "bad";
  if (
    lower.includes("generating") ||
    lower.includes("waiting for provider") ||
    lower.includes("recovering") ||
    lower.includes("integrating") ||
    lower.includes("testing") ||
    lower.includes("checkpointing")
  ) {
    return "warn";
  }
  return "neutral";
}

export function CoderWorkersPanel({ summary }: { summary: CoderWorkerSummary | null }) {
  if (!summary) return null;
  const workers = summary.workers || [];
  const tasks = summary.tasks || [];
  const completedFiles = summary.completed_files || [];
  const failedFiles = summary.failed_files || [];

  return (
    <div className="border-b border-border/60 bg-card/30 px-3 py-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold uppercase tracking-wider text-foreground">
            Parallel Coder Orchestrator
          </span>
          <Badge tone={summary.active_worker_count && summary.active_worker_count > 0 ? "warn" : "neutral"}>
            Active workers: {summary.active_worker_count ?? 0} / {summary.max_workers ?? 3}
          </Badge>
          <Badge tone="neutral">
            Stage budget: {Math.round(summary.stage_deadline_seconds ?? 180)}s · Remaining: {Math.max(0, Math.round(summary.remaining_seconds ?? 0))}s
          </Badge>
          <Badge tone={stateTone(summary.checkpoint_status || "ready")}>
            Checkpoint: {summary.checkpoint_status || "ready"}
          </Badge>
          <Badge tone={stateTone(summary.integration_test_status || "pending")}>
            Integration: {summary.integration_test_status || "pending"}
          </Badge>
          {(summary.repair_attempts ?? 0) > 0 && (
            <Badge tone="warn">Repairs: {summary.repair_attempts}</Badge>
          )}
        </div>
        <div className="text-[11px] text-muted-foreground">
          Completed: {completedFiles.length} · Failed: {failedFiles.length}
        </div>
      </div>

      {workers.length > 0 && (
        <div className="mt-2.5 grid grid-cols-1 gap-2 md:grid-cols-3">
          {workers.map((worker) => (
            <div
              key={worker.worker_id}
              className="rounded-lg border border-border/60 bg-background/60 p-2.5"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-foreground">{worker.title}</span>
                <Badge tone={stateTone(worker.ui_state)}>{worker.ui_state}</Badge>
              </div>
              <p className="mt-1 font-mono text-[11px] text-foreground">
                Task: {worker.assigned_task}
              </p>
              {worker.current_request && (
                <p className="mt-0.5 truncate text-[11px] text-muted-foreground">
                  {worker.current_request}
                </p>
              )}
              <div className="mt-1 flex items-center justify-between text-[10px] text-muted-foreground">
                <span>Elapsed: {((worker.elapsed_ms || 0) / 1000).toFixed(1)}s</span>
                <span>Attempt {worker.attempts || 1}</span>
              </div>
            </div>
          ))}
        </div>
      )}

      {tasks.length > 0 && (
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          {tasks.map((task) => (
            <div
              key={task.task_id}
              className="inline-flex items-center gap-1.5 rounded-md border border-border/60 bg-background/50 px-2 py-1 text-[11px]"
            >
              <span className="font-mono">{task.path}</span>
              <Badge tone={stateTone(task.ui_state || task.status)}>
                {task.ui_state || task.status}
              </Badge>
              {task.reused_from_checkpoint && (
                <span className="text-[10px] text-muted-foreground">(checkpoint)</span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
