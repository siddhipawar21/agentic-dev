"use client";

import { useEffect, useState } from "react";
import { parseServerTime, progressFraction, progressView, type ProgressEvent } from "@/lib/run-progress";

export function RunProgress({
  phase,
  status,
  events,
  iteration = 0,
  error,
  startedAt,
  operation,
  diagnostic,
}: {
  phase?: string | null;
  status?: string | null;
  events: ProgressEvent[];
  iteration?: number;
  error?: string | null;
  startedAt?: string | null;
  operation?: string | null;
  diagnostic?: string | null;
}) {
  const [now, setNow] = useState(() => Date.now());
  const view = progressView({ phase, status, events, iteration, error, diagnostic });
  const started = parseServerTime(startedAt);
  const elapsed = Number.isFinite(started) ? Math.max(0, Math.floor((now - started) / 1000)) : null;
  const fraction = progressFraction(view.marks);

  useEffect(() => {
    if (view.terminal || !Number.isFinite(started)) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [view.terminal, started]);

  return (
    <section className="border-b border-border bg-card px-3 py-3 text-foreground" aria-live="polite" role="status">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-sm font-medium">{view.message}</p>
        <p className="font-mono text-[11px] text-muted-foreground">
          {view.stage} · {view.agent}
          {view.retrying ? ` · repair ${Math.max(1, iteration)}` : ""} · {elapsed == null ? "stage time not recorded" : `${elapsed}s since last progress`}
        </p>
      </div>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden>
        <div className="h-full rounded-full bg-primary" style={{ width: `${Math.round(fraction * 100)}%` }} />
      </div>
      <ol className="mt-3 flex flex-wrap gap-1.5">
        {view.stages.map((stage, index) => {
          const mark = view.marks[index];
          const tone =
            mark === "complete"
              ? "border-border bg-muted text-foreground"
              : mark === "active"
                ? "border-primary bg-primary text-primary-foreground"
                : mark === "failed"
                  ? "border-destructive bg-destructive text-destructive-foreground"
                  : "border-border bg-card text-muted-foreground";
          return (
            <li key={stage} className={`rounded-md border px-2 py-1 text-[10px] tracking-wide ${tone}`}>
              {stage}
            </li>
          );
        })}
      </ol>
      {operation ? <p className="mt-2 text-xs text-muted-foreground">Current operation: {operation}</p> : null}
      {view.activity ? <p className="mt-2 text-xs text-muted-foreground">Latest activity: {view.activity}</p> : null}
      {diagnostic ? <p className="mt-2 break-words text-xs text-muted-foreground">{diagnostic}</p> : null}
      {error ? <p className="mt-2 break-words text-sm text-destructive">{error}</p> : null}
    </section>
  );
}
