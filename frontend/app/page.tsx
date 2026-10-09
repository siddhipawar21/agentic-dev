"use client";

import { useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { SHELF_VOLUMES } from "@/lib/workflow-visual";
import { useActiveRun } from "@/components/active-run-provider";
import { useAuth } from "@/components/app-frame";
import { loginUrl } from "@/lib/auth";
import Link from "next/link";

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
  const { user } = useAuth();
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

  function goWorkspace(href: string) {
    if (user) router.push(href);
    else router.push(loginUrl(href));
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
                <p className="landing-kicker">{volume.title}</p>
                <p className="landing-copy mt-2 max-w-xl text-sm font-medium leading-6">{volume.purpose}</p>
              </div>
              <button type="button" className="landing-close" onClick={closeBook} aria-label="Close selected volume">
                × Close
              </button>
            </div>
            <div className="mt-4 flex flex-wrap gap-2">
              <Button type="button" size="sm" onClick={() => goWorkspace(actionHref)}>
                {actionLabel}
              </Button>
              <Button type="button" size="sm" variant="outline" onClick={() => goWorkspace("/command-center")}>
                Start development
              </Button>
            </div>
          </aside>
        ) : (
          <div className="landing-actions-bar">
            <p className="landing-copy text-sm font-medium">Select a volume, or enter the platform.</p>
            <div className="flex flex-wrap items-center gap-3">
              <Button type="button" size="sm" onClick={() => goWorkspace("/command-center")}>
                Start development
              </Button>
              <Link className="text-xs text-[#f4f1ea] underline underline-offset-2" href="/terms">
                Terms
              </Link>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
