"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { SHELF_VOLUMES } from "@/lib/workflow-visual";
import { useActiveRun } from "@/components/active-run-provider";

const CompleteShelfScene = dynamic(
  () => import("@/components/complete-shelf-scene").then((m) => m.CompleteShelfScene),
  { ssr: false, loading: () => null },
);

const VOLUME_HREF: Record<string, string> = {
  planner: "/projects/new",
  coder: "/command-center",
  tester: "/agents/tester",
  reviewer: "/agents/reviewer",
  evaluation: "/evaluations",
  memory: "/memory",
  preview: "/command-center",
};

export default function LandingPage() {
  const router = useRouter();
  const { run } = useActiveRun();
  const [selected, setSelected] = useState<number | null>(null);
  const [closeNonce, setCloseNonce] = useState(0);
  const skipUntil = useRef(Date.now() + 1200);
  const volume = selected === null ? null : SHELF_VOLUMES[selected];
  const runHref = run ? `/runs/${run.id}` : "/command-center";

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeBook();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  function onVolumeSelect(index: number) {
    if (index < 0) {
      closeBook();
      return;
    }
    if (Date.now() < skipUntil.current) return;
    setSelected(index);
  }

  function closeBook() {
    setSelected(null);
    setCloseNonce((n) => n + 1);
  }

  function startDevelopment() {
    router.push("/command-center");
  }

  const actionHref =
    volume?.id === "preview" && run
      ? runHref
      : volume
        ? VOLUME_HREF[volume.id]
        : "/command-center";

  const actionLabel =
    volume?.id === "planner"
      ? "Open Planner"
      : volume
        ? `Open ${volume.title}`
        : "Start development";

  return (
    <div className="landing-page">
      <section className="landing-shelf" aria-label="Aegis Forge Complete Shelf">
        <CompleteShelfScene variant="stage" onVolumeSelect={onVolumeSelect} closeNonce={closeNonce} />

        {volume ? (
          <aside className="landing-book-panel" aria-live="polite">
            <div className="flex items-start justify-between gap-4">
              <div>
                <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-[#e08a5c]">{volume.title}</p>
                <p className="mt-2 max-w-xl text-sm font-medium leading-6 text-[#f4f1ea]">{volume.purpose}</p>
              </div>
              <button
                type="button"
                className="shrink-0 rounded-sm bg-white/10 px-2 py-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-white hover:bg-white/20"
                onClick={closeBook}
                aria-label="Close selected volume"
              >
                × Close
              </button>
            </div>
            <div className="mt-4 flex flex-wrap gap-2">
              <Button asChild size="sm">
                <Link href={actionHref}>{actionLabel}</Link>
              </Button>
              <Button type="button" size="sm" variant="outline" onClick={startDevelopment}>
                Start development
              </Button>
            </div>
          </aside>
        ) : (
          <div className="landing-actions-bar">
            <p className="text-sm font-medium text-[#f4f1ea]">Select a volume, or enter the platform.</p>
            <Button type="button" size="sm" onClick={startDevelopment}>
              Start development
            </Button>
          </div>
        )}
      </section>
    </div>
  );
}
