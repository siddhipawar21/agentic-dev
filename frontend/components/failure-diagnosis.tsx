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
    <section className="border-b border-red-900/40 bg-red-950/30 p-4 text-sm">
      <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-red-200">{data.agent} failed</p>
      <p className="mt-1 font-medium text-zinc-50">{data.stage}</p>
      <p className="mt-2 text-zinc-100">{data.actual_error}</p>
      {data.likely_cause && (
        <p className="mt-2 text-zinc-200">
          <span className="text-zinc-400">Cause: </span>
          {data.likely_cause}
        </p>
      )}
      {!!data.recommended_solutions?.length && (
        <ol className="mt-3 list-decimal space-y-1 pl-5 text-zinc-100">
          {data.recommended_solutions.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ol>
      )}
      {data.logs ? <pre className="mt-3 max-h-40 overflow-auto bg-black/50 p-3 font-mono text-[11px] text-zinc-200">{data.logs}</pre> : null}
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
          className="h-9 min-w-0 flex-1 rounded-md border border-white/15 bg-black/40 px-3 text-xs text-white"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          aria-label="Ask the failure assistant"
        />
        <Button size="sm" variant="outline" disabled={busy} onClick={() => void ask()}>
          Ask
        </Button>
      </div>
      {reply && <p className="mt-2 whitespace-pre-wrap text-xs text-zinc-100">{reply}</p>}
    </section>
  );
}
