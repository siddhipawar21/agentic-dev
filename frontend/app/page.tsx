"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SHELF_VOLUMES } from "@/lib/workflow-visual";

export default function LandingPage() {
  return (
    <div className="relative min-h-[72vh]">
      <section className="panel-glass max-w-xl p-6 md:p-8">
        <p className="text-[11px] uppercase tracking-[0.18em] text-[#c87046]">AI software engineering command center</p>
        <h1 className="mt-3 font-serif text-4xl tracking-tight md:text-5xl">Aegis Forge</h1>
        <p className="mt-4 text-sm leading-7 text-muted-foreground">
          Describe software. Specialized agents plan, generate, test, review, evaluate, and run it. The shelf is the
          factory: seven volumes, one workflow.
        </p>
        <p className="mt-3 font-serif text-sm tracking-wide text-foreground/80">
          PLAN → APPROVE → BUILD → TEST → REVIEW → EVALUATE → RUN
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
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
      <ul className="mt-6 grid gap-2 md:grid-cols-2 lg:max-w-xl">
        {SHELF_VOLUMES.map((v) => (
          <li key={v.id} className="panel-glass px-4 py-3">
            <p className="font-serif text-lg">{v.title}</p>
            <p className="mt-1 text-xs leading-5 text-muted-foreground">{v.purpose}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
