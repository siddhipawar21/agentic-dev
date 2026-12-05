import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Card } from "@/components/ui/card";
import { workspaceMeta } from "@/lib/metadata";

const DOCS: Record<string, { title: string; body: string }> = {
  architecture: {
    title: "Architecture",
    body: `User request → FastAPI → LangGraph orchestrator → Planner → Coder → Tester → Reviewer → Evaluation harness → PASS (start isolated runtime + live preview) or FAIL with feedback-driven re-execution.

Persistent memory sits beside every agent:
- SQLite episodic (sessions, events, runs, evaluations)
- ChromaDB semantic (requirements, decisions, failures, solutions)

Generated software is confined to generated_projects/<project_id>/.`,
  },
  agents: {
    title: "Agents",
    body: `Planner returns structured plans and never writes the final implementation.
Coder writes files through WorkspaceService.
Tester executes pytest; it does not invent pass/fail.
Reviewer inspects plan compliance and cannot approve failed tests.`,
  },
  memory: {
    title: "Memory",
    body: `MemoryService is the only agent-facing interface.
store_memory / retrieve_memory / search_semantic_memory / delete_memory operate on ChromaDB.
EpisodicMemory records chronological agent_events in SQLite.
Dual-layer retrieve_for_agents() merges both for planner/coder/tester/reviewer.`,
  },
  evaluation: {
    title: "Evaluation harness",
    body: `EvaluationHarness composes SyntaxEvaluator, TestEvaluator, RequirementEvaluator, ReviewEvaluator, OverallEvaluator.
Numeric scores are omitted (null → UI “Not measured”) unless an evaluator actually computes one.
The harness uses executed tests, files on disk, and the reviewer result. It does not invent a passing score.`,
  },
  api: {
    title: "API",
    body: `OpenAPI: GET /docs on the FastAPI service.
POST /api/projects, GET /api/projects, GET /api/projects/{id}
POST /api/workflow/run, GET /api/workflow/{run_id}, /status, /events, /stream (SSE)
POST /api/workflow/{run_id}/cancel
GET /api/memory/{project_id}, POST /api/memory/search
GET /api/evaluation/{run_id}
GET /health`,
  },
  workflow: {
    title: "Workflow",
    body: `START → retrieve_memory → planner → coder → tester → reviewer → evaluation
PASS → finalize
FAIL → generate_feedback → retrieve_memory (skip_to target) until max_iterations.
Routing examples: code/syntax → coder; tests → coder; requirements → planner; review → coder.`,
  },
  configuration: {
    title: "Configuration",
    body: `Copy .env.example to .env. The process starts without keys and reports that the provider is not configured.
Set LLM_PROVIDER and the matching server-side API key. The planner, coder, and reviewer call that provider. A missing key stops the run.`,
  },
  security: {
    title: "Security",
    body: `Path sandboxing, file-type allowlist, subprocess allowlist (pytest only), CORS, rate limits, secret redaction in logs, no keys in the frontend bundle.`,
  },
  deployment: {
    title: "Deployment",
    body: `Local: backend uvicorn on 18765, frontend next on 43123.
Docker Compose builds both images and mounts volumes for sqlite, chroma, and generated_projects.
Production should set APP_ENV=production and restrict CORS_ORIGINS.`,
  },
};

export async function generateMetadata({ params }: { params: Promise<{ slug: string }> }): Promise<Metadata> {
  const { slug } = await params;
  const doc = DOCS[slug];
  return workspaceMeta(doc?.title || "Docs");
}

export default async function DocPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const doc = DOCS[slug];
  if (!doc) notFound();
  return (
    <Card className="prose prose-invert max-w-none">
      <h1 className="text-2xl font-semibold">{doc.title}</h1>
      <pre className="mt-4 whitespace-pre-wrap font-sans text-sm leading-7 text-muted-foreground">{doc.body}</pre>
    </Card>
  );
}
