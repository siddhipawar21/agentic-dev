"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/card";
import { SHELF_VOLUMES } from "@/lib/workflow-visual";
import { useActiveRun } from "@/components/active-run-provider";

const CompleteShelfScene = dynamic(
  () => import("@/components/complete-shelf-scene").then((m) => m.CompleteShelfScene),
  { ssr: false, loading: () => null },
);

const VOLUME_HREF: Record<string, string> = {
  planner: "/agents/planner",
  coder: "/agents/coder",
  tester: "/agents/tester",
  reviewer: "/agents/reviewer",
  evaluation: "/evaluations",
  memory: "/memory",
  preview: "/runs",
};

export default function LandingPage() {
  const { run, project, evals, loading } = useActiveRun();
  const [selected, setSelected] = useState(0);
  const volume = SHELF_VOLUMES[selected] ?? SHELF_VOLUMES[0];
  const latestEval = evals.at(-1);
  const href = VOLUME_HREF[volume.id] || "/dashboard";
  const evalHref = run ? `/evaluations/${run.id}` : "/evaluations";
  const runHref = run ? `/runs/${run.id}` : null;

  const previewLabel = useMemo(() => {
    const phase = (run?.phase || "").toUpperCase();
    if (!run) return null;
    if (phase === "PREVIEW_RUNNING" || phase === "COMPLETED") return "Healthy";
    if (phase === "STARTING_PREVIEW") return "Starting";
    return "Not available yet";
  }, [run]);

  const testSummary = useMemo(() => {
    const criteria = latestEval?.criteria || [];
    const tests = criteria.find((c) => String(c.name).toLowerCase().includes("test"));
    if (!tests) return null;
    if (tests.passed === true) return "PASS";
    if (tests.passed === false) return "FAIL";
    return "Not measured";
  }, [latestEval]);

  return (
    <div className="landing-page">
      <section className="landing-shelf" aria-label="Aegis Forge Complete Shelf">
        <CompleteShelfScene variant="stage" onVolumeSelect={setSelected} />
      </section>

      <section className="landing-context" aria-live="polite">
        <p className="text-[11px] uppercase tracking-[0.16em] text-[#c87046]">{volume.title}</p>
        <p className="mt-2 max-w-xl text-sm leading-6 text-muted-foreground">{volume.purpose}</p>
        <div className="mt-4">
          <Button asChild size="sm">
            <Link href={volume.id === "preview" && runHref ? runHref : href}>Open {volume.title}</Link>
          </Button>
        </div>
      </section>

      <section className="landing-actions">
        <div className="landing-eval">
          <p className="text-[11px] uppercase tracking-[0.16em] text-muted-foreground">Evaluation</p>
          {loading && !run ? (
            <p className="mt-1 text-sm text-muted-foreground">Loading…</p>
          ) : latestEval ? (
            <p className="mt-1 flex flex-wrap items-center gap-2 text-sm">
              {project?.name ? <span>{project.name}</span> : null}
              <Badge tone={latestEval.status === "PASS" ? "ok" : "bad"}>{latestEval.status}</Badge>
              {testSummary ? <span className="text-muted-foreground">Tests: {testSummary}</span> : null}
              {previewLabel ? <span className="text-muted-foreground">Preview: {previewLabel}</span> : null}
            </p>
          ) : (
            <p className="mt-1 text-sm text-muted-foreground">No evaluation available yet.</p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {latestEval ? (
            <Button asChild size="sm" variant="outline">
              <Link href={evalHref}>Evaluate</Link>
            </Button>
          ) : (
            <Button asChild size="sm" variant="outline">
              <Link href="/projects/new">Start development</Link>
            </Button>
          )}
          {runHref && (
            <Button asChild size="sm" variant="outline">
              <Link href={runHref}>View current run</Link>
            </Button>
          )}
          <Button asChild size="sm" variant="outline">
            <Link href="/dashboard">Open command center</Link>
          </Button>
        </div>
      </section>
    </div>
  );
}
