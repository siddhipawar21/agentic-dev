"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import { ArrowRight, Brain, GitBranch, ShieldCheck, Workflow } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { SystemScene } from "@/components/system-scene";

export default function LandingPage() {
  return (
    <div className="space-y-16">
      <section className="grid items-center gap-10 lg:grid-cols-2">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-accent">Academic multi-agent platform</p>
          <h1 className="mt-3 text-4xl font-semibold tracking-tight md:text-5xl">Multi-Agent AI Software Development</h1>
          <p className="mt-4 text-lg text-muted-foreground">Plan. Code. Test. Review. Evaluate.</p>
          <p className="mt-3 max-w-xl text-sm leading-6 text-muted-foreground">
            A coordinated team of specialized agents orchestrated by LangGraph, backed by SQLite episodic memory and ChromaDB
            semantic memory, with a real evaluation harness and controlled re-execution.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            <Button asChild size="lg" variant="accent">
              <Link href="/projects/new">
                Start Development <ArrowRight className="h-4 w-4" />
              </Link>
            </Button>
            <Button asChild size="lg" variant="outline">
              <Link href="/docs">Read architecture</Link>
            </Button>
          </div>
        </div>
        <SystemScene />
      </section>

      <section className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        {[
          { title: "How it works", text: "Submit a request. FastAPI starts a LangGraph run across four agents.", icon: Workflow },
          { title: "Persistent memory", text: "Chronology in SQLite. Meaning in ChromaDB. One retrieval interface.", icon: Brain },
          { title: "Evaluation harness", text: "Syntax, tests, requirements, and review — extensible evaluators.", icon: ShieldCheck },
          { title: "Workflow", text: "PASS delivers artifacts. FAIL routes feedback to the relevant stage.", icon: GitBranch },
        ].map((s) => (
          <Card key={s.title}>
            <s.icon className="mb-3 h-5 w-5 text-accent" />
            <h2 className="font-semibold">{s.title}</h2>
            <p className="mt-2 text-sm text-muted-foreground">{s.text}</p>
          </Card>
        ))}
      </section>

      <section>
        <h2 className="text-2xl font-semibold">Agent architecture</h2>
        <div className="mt-4 grid gap-4 md:grid-cols-4">
          {["Planner — requirements and tasks", "Coder — workspace files", "Tester — executes pytest", "Reviewer — quality vs plan"].map((t) => (
            <Card key={t}>
              <p className="text-sm">{t}</p>
            </Card>
          ))}
        </div>
      </section>

      <section className="grid gap-4 md:grid-cols-3">
        <Card>
          <h3 className="font-semibold">Technology stack</h3>
          <p className="mt-2 text-sm text-muted-foreground">Python, FastAPI, LangGraph, LangChain, OpenAI, SQLite, ChromaDB, GitHub API, Docker, Git, Next.js, React Three Fiber.</p>
        </Card>
        <Card>
          <h3 className="font-semibold">AI voice assistant</h3>
          <p className="mt-2 text-sm text-muted-foreground">Browser Web Speech API with a pluggable provider later. Commands never invent run history.</p>
        </Card>
        <Card>
          <h3 className="font-semibold">Security</h3>
          <p className="mt-2 text-sm text-muted-foreground">Path sandboxing, allowlisted test execution, CORS, rate limits, secrets only via environment variables.</p>
        </Card>
      </section>

      <motion.section initial={{ opacity: 0, y: 12 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true }} className="glass rounded-3xl p-8">
        <h2 className="text-2xl font-semibold">Ready to run a development cycle</h2>
        <p className="mt-2 text-sm text-muted-foreground">Works in DEMO MODE without API keys. Connect OpenAI later through .env.</p>
        <Button asChild className="mt-4" variant="accent">
          <Link href="/dashboard">Open command center</Link>
        </Button>
      </motion.section>
    </div>
  );
}
