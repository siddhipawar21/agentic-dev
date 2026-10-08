"use client";

import Link from "next/link";
import dynamic from "next/dynamic";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SHELF_VOLUMES } from "@/lib/workflow-visual";
import { useActiveRun } from "@/components/active-run-provider";

const CompleteShelfScene = dynamic(
  () => import("@/components/complete-shelf-scene").then((m) => m.CompleteShelfScene),
  { ssr: false },
);

const STEPS = ["REQUEST", "PLAN", "BUILD", "TEST", "REVIEW", "EVALUATE", "RUN"];

export default function LandingPage() {
  const { volumeIndex } = useActiveRun();

  return (
    <div className="landing-page">
      <section className="landing-hero">
        <p className="text-[11px] uppercase tracking-[0.2em] text-[#c87046]">AI software engineering command center</p>
        <h1 className="mt-3 font-serif text-5xl tracking-tight md:text-6xl">Aegis Forge</h1>
        <p className="mx-auto mt-4 max-w-xl text-sm leading-7 text-muted-foreground">
          Describe software. Specialized agents plan, generate, test, review, evaluate, and run it.
        </p>
        <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
          <Button asChild size="lg">
            <Link href="/projects/new">
              Start development <ArrowRight className="h-4 w-4" />
            </Link>
          </Button>
          <Button asChild size="lg" variant="outline">
            <Link href="/dashboard">Open command center</Link>
          </Button>
        </div>
      </section>

      <section className="landing-shelf" aria-label="ThreeUI Complete Shelf">
        <CompleteShelfScene volumeIndex={volumeIndex} variant="stage" />
      </section>

      <section className="landing-band">
        <p className="text-[11px] uppercase tracking-[0.18em] text-[#c87046]">Capabilities</p>
        <ul className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {SHELF_VOLUMES.map((v) => (
            <li key={v.id}>
              <p className="font-serif text-2xl">{v.title}</p>
              <p className="mt-2 text-sm leading-6 text-muted-foreground">{v.purpose}</p>
            </li>
          ))}
        </ul>
      </section>

      <section className="landing-band landing-band--pipeline" aria-label="Workflow">
        <ol className="flex flex-wrap items-center justify-center gap-x-3 gap-y-2 font-serif text-lg md:text-xl">
          {STEPS.map((step, i) => (
            <li key={step} className="flex items-center gap-3">
              <span>{step}</span>
              {i < STEPS.length - 1 && <span className="text-[#c87046]">→</span>}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
