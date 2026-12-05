"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { useActiveRun } from "@/components/active-run-provider";

type Diagnosis = {
  failed?: boolean;
  stage?: string;
  agent?: string;
  actual_error?: string;
  logs?: string;
  likely_cause?: string;
  context_note?: string;
  recommended_solutions?: string[];
  next_steps?: string[];
  affected_files?: string[];
  test_status?: string;
  evaluation_failures?: string[];
};

export function FailureDiagnosis({ runId }: { runId: string }) {
  const [data, setData] = useState<Diagnosis | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [question, setQuestion] = useState("What should I do?");
  const [reply, setReply] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { run } = useActiveRun();

  useEffect(() => {
    api.workflow
      .diagnose(runId)
      .then((row) => setData(row as Diagnosis))
      .catch((e) => setError(e instanceof Error ? e.message : "Could not load diagnosis"));
  }, [runId, run?.status, run?.phase]);

  if (error) return <p className="text-sm text-destructive">{error}</p>;
  if (!data?.failed) return null;

  async function ask() {
    setBusy(true);
    try {
      const res = await api.assistant({ message: question, run_id: runId });
      setReply(res.reply);
    } catch (e) {
      setReply(e instanceof Error ? e.message : "Assistant unavailable");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="min-w-0 border-b border-destructive/40 bg-destructive/10 p-4 text-sm text-foreground">
      <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-destructive">{data.agent} failed</p>
      <p className="mt-1 font-medium">{data.stage}</p>
      <p className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap break-words">{data.actual_error}</p>
      {data.likely_cause && (
        <p className="mt-2 break-words">
          <span className="text-muted-foreground">Cause: </span>
          {data.likely_cause}
        </p>
      )}
      {data.context_note ? <p className="mt-2 text-muted-foreground">{data.context_note}</p> : null}
      {!!data.recommended_solutions?.length && (
        <ol className="mt-3 list-decimal space-y-1 pl-5">
          {data.recommended_solutions.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ol>
      )}
      {data.logs ? (
        <div className="mt-3">
          <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-muted-foreground">Complete pytest traceback</p>
          <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words bg-background p-3 font-mono text-[11px] text-foreground">{data.logs}</pre>
        </div>
      ) : null}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button
          size="sm"
          onClick={() =>
            api.workflow
              .retry(runId)
              .then(() => window.location.reload())
              .catch((e) => setError(e instanceof Error ? e.message : "Retry failed"))
          }
          disabled={busy}
        >
          Retry failed stage
        </Button>
        {run?.project_id ? (
          <Button asChild size="sm" variant="outline">
            <Link href={`/files/${run.project_id}`}>Edit files</Link>
          </Button>
        ) : null}
        <Button size="sm" variant="outline" onClick={() => setQuestion("Why did this happen?")}>
          Why did this happen?
        </Button>
      </div>
      <div className="mt-3 flex min-w-0 gap-2">
        <input
          className="h-9 min-w-0 flex-1 rounded-md border border-input bg-background px-3 text-xs text-foreground"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          aria-label="Ask the failure assistant"
        />
        <Button size="sm" variant="outline" disabled={busy} onClick={() => void ask()}>
          Ask
        </Button>
      </div>
      {reply && <p className="mt-2 whitespace-pre-wrap text-xs text-foreground">{reply}</p>}
    </section>
  );
}
