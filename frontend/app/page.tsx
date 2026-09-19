"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ArchitectureDiagram } from "@/components/wallpaper-scene";

export default function LandingPage() {
  return (
    <div className="space-y-16">
      <section className="max-w-2xl pt-6">
        <p className="text-xs font-medium uppercase tracking-[0.16em] text-muted-foreground">Multi-agent development platform</p>
        <h1 className="mt-4 text-4xl font-semibold tracking-tight md:text-[2.75rem] md:leading-tight">
          Plan, implement, test, and evaluate software with a coordinated agent team
        </h1>
        <p className="mt-4 text-[15px] leading-7 text-muted-foreground">
          Submit a request. FastAPI starts a LangGraph run across Planner, Coder, Tester, and Reviewer. Dual memory and an
          evaluation harness decide pass, fail, and re-execution. Demo mode is labeled; test results come from pytest.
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
      </section>

      <section>
        <h2 className="text-sm font-medium text-muted-foreground">Workflow</h2>
        <div className="mt-3">
          <ArchitectureDiagram />
        </div>
      </section>

      <section className="grid gap-px overflow-hidden rounded-xl border border-border bg-border md:grid-cols-2">
        {[
          { title: "Orchestration", text: "LangGraph sequences retrieve-memory, the four agents, evaluation, and targeted feedback." },
          { title: "Persistent memory", text: "SQLite stores chronology. ChromaDB stores semantic context. Agents share one retrieval interface." },
          { title: "Evaluation harness", text: "Syntax, executed tests, requirements, and review. Scores stay “Not measured” unless computed." },
          { title: "Controls", text: "Sandboxed workspaces, allowlisted pytest, environment-based secrets, CORS and rate limits." },
        ].map((s) => (
          <div key={s.title} className="bg-card/95 p-6">
            <h2 className="text-sm font-semibold">{s.title}</h2>
            <p className="mt-2 text-sm leading-6 text-muted-foreground">{s.text}</p>
          </div>
        ))}
      </section>

      <section className="grid gap-6 md:grid-cols-3">
        <Card>
          <h3 className="text-sm font-semibold">Stack</h3>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">Python, FastAPI, LangGraph, LangChain, SQLite, ChromaDB, Next.js. OpenAI and GitHub are optional.</p>
        </Card>
        <Card>
          <h3 className="text-sm font-semibold">Assistant</h3>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">Chat and optional Web Speech. Answers are grounded in stored runs, not invented events.</p>
        </Card>
        <Card>
          <h3 className="text-sm font-semibold">Configuration</h3>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">Starts without API keys in labeled demo mode. Set OPENAI_API_KEY when you want live generation.</p>
        </Card>
      </section>
    </div>
  );
}
