"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { CommandCenterScene } from "@/components/command-center-scene";

export default function LandingPage() {
  return (
    <div className="space-y-12">
      <section className="grid gap-8 lg:grid-cols-[1.1fr_0.9fr] lg:items-center">
        <div>
          <p className="text-xs font-medium uppercase tracking-[0.16em] text-muted-foreground">AI software engineering command center</p>
          <h1 className="mt-4 text-4xl font-semibold tracking-tight md:text-[2.7rem] md:leading-tight">
            Plan, execute, verify, improve, then preview the running project
          </h1>
          <p className="mt-4 text-[15px] leading-7 text-muted-foreground">
            LangGraph coordinates Planner, Coder, Tester, and Reviewer. The evaluation harness decides PASS or FAIL.
            Generated applications run in an isolated sandbox and appear in the live preview — download is secondary.
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <Button asChild size="lg">
              <Link href="/projects/new">
                Start development <ArrowRight className="h-4 w-4" />
              </Link>
            </Button>
            <Button asChild size="lg" variant="outline">
              <Link href="/dashboard">Open workspace</Link>
            </Button>
          </div>
        </div>
        <CommandCenterScene interactive />
      </section>
      <section className="grid gap-px overflow-hidden rounded-xl border border-border bg-border md:grid-cols-3">
        {[
          { title: "Build", text: "Coder writes real files under generated_projects/<id>/." },
          { title: "Verify", text: "Tester executes pytest. Evaluation inspects files, tests, and review." },
          { title: "Preview", text: "Isolated runtime and reverse proxy. Interact with the generated API in the right panel." },
        ].map((s) => (
          <div key={s.title} className="bg-card/95 p-6">
            <h2 className="text-sm font-semibold">{s.title}</h2>
            <p className="mt-2 text-sm leading-6 text-muted-foreground">{s.text}</p>
          </div>
        ))}
      </section>
      <section className="grid gap-6 md:grid-cols-3">
        <Card>
          <h3 className="text-sm font-semibold">Memory</h3>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">Local SQLite episodic + ChromaDB semantic. Not claimed as cloud-hosted.</p>
        </Card>
        <Card>
          <h3 className="text-sm font-semibold">Demo and Real</h3>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">Demo Mode is labeled. Real Mode uses your LLM key and still writes, tests, and previews actual projects.</p>
        </Card>
        <Card>
          <h3 className="text-sm font-semibold">Command palette</h3>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">Ctrl/Cmd+K. Dark, light, and system themes persist locally.</p>
        </Card>
      </section>
    </div>
  );
}
