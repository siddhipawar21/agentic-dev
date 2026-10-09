"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { Badge, Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import type { Project } from "@/types";
import { Suspense } from "react";

function MemoryInner() {
  const params = useSearchParams();
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState(params.get("project") || "");
  const [view, setView] = useState<Record<string, unknown> | null>(null);
  const [hits, setHits] = useState<{ id: string; content: string; metadata: Record<string, unknown>; relevance: number | null; store: string }[]>([]);
  const [query, setQuery] = useState("");
  const [agent, setAgent] = useState("");
  const [memoryType, setMemoryType] = useState("");
  const [error, setError] = useState<string | null>(null);

  const [status, setStatus] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    api.memoryStatus().then(setStatus).catch(() => setStatus(null));
    api.projects.list().then((list) => {
      setProjects(list);
      setProjectId((current) => current || list[0]?.id || "");
    });
  }, []);

  useEffect(() => {
    if (!projectId) return;
    api.memory.project(projectId).then(setView).catch((e) => setError(e.message));
  }, [projectId]);

  async function search(e: FormEvent) {
    e.preventDefault();
    try {
      const res = await api.memory.search({ query, project_id: projectId || undefined, agent: agent || undefined, memory_type: memoryType || undefined });
      setHits(res);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Memory search failed");
    }
  }

  const events = useMemo(() => (view?.episodic_events as Array<Record<string, unknown>>) || [], [view]);
  const semantic = useMemo(() => (view?.semantic as Array<Record<string, unknown>>) || [], [view]);

  return (
    <div className="space-y-6">
      <div>
        <p className="text-[11px] uppercase tracking-[0.18em] text-muted-foreground">Dual-layer store</p>
        <h1 className="mt-1 font-serif text-3xl tracking-tight">Memory</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Episodic memory is SQLite. Semantic memory is ChromaDB. Hosting is local unless cloud mode is explicitly enabled.
        </p>
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        <Card>
          <p className="text-xs uppercase tracking-wider text-muted-foreground">Mode</p>
          <p className="mt-1 font-semibold">{String(status?.mode || "local")}</p>
        </Card>
        <Card>
          <p className="text-xs uppercase tracking-wider text-muted-foreground">SQLite · episodic</p>
          <p className="mt-1 font-semibold">{(status?.sqlite as { connected?: boolean } | undefined)?.connected ? "Connected" : "Unknown"}</p>
          <p className="text-xs text-muted-foreground">Local persistence</p>
        </Card>
        <Card>
          <p className="text-xs uppercase tracking-wider text-muted-foreground">ChromaDB · semantic</p>
          <p className="mt-1 font-semibold">{(status?.chromadb as { connected?: boolean } | undefined)?.connected ? "Connected" : "Unknown"}</p>
          <p className="text-xs text-muted-foreground">Local persistence</p>
        </Card>
      </div>
      {error && <p className="text-sm text-destructive">{error}</p>}
      <form className="flex flex-wrap gap-2" onSubmit={search}>
        <select className="h-10 min-w-0 max-w-full rounded-lg border border-border bg-background px-2 text-sm" value={projectId} onChange={(e) => setProjectId(e.target.value)} aria-label="Project">
          <option value="">All / select project</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <input className="h-10 min-w-0 w-full flex-1 rounded-lg border border-border bg-background px-3 text-sm sm:min-w-[180px]" placeholder="Search project memory..." value={query} onChange={(e) => setQuery(e.target.value)} />
        <input className="h-10 w-full min-w-0 rounded-lg border border-border bg-background px-3 text-sm sm:w-32" placeholder="Agent" value={agent} onChange={(e) => setAgent(e.target.value)} />
        <input className="h-10 w-full min-w-0 rounded-lg border border-border bg-background px-3 text-sm sm:w-36" placeholder="Memory type" value={memoryType} onChange={(e) => setMemoryType(e.target.value)} />
        <Button type="submit" variant="accent">
          Search
        </Button>
      </form>

      {hits.length > 0 && (
        <div className="grid gap-3 md:grid-cols-2">
          {hits.map((h) => (
            <Card key={h.id}>
              <div className="flex justify-between gap-2">
                <Badge>{h.store}</Badge>
                <span className="text-xs text-muted-foreground">
                  Relevance: {h.relevance === null ? "Not measured" : h.relevance.toFixed(3)}
                </span>
              </div>
              <p className="mt-2 text-sm">{h.content}</p>
              <p className="mt-2 font-mono text-[11px] text-muted-foreground">{JSON.stringify(h.metadata)}</p>
            </Card>
          ))}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="font-semibold">Episodic memory · SQLite</h2>
          <p className="mt-1 text-xs text-muted-foreground">{events.length} events</p>
          <div className="mt-3 max-h-[480px] space-y-2 overflow-auto">
            {events.length === 0 && <p className="text-sm text-muted-foreground">No episodic events yet.</p>}
            {events.map((e) => (
              <div key={String(e.id)} className="rounded-lg border border-border p-3 text-xs">
                <div className="flex justify-between">
                  <span className="font-medium">{String(e.agent)} · {String(e.event)}</span>
                  <span className="text-muted-foreground">{String(e.timestamp)}</span>
                </div>
                <p className="mt-1 text-muted-foreground">session {String(e.session_id).slice(0, 8)}</p>
              </div>
            ))}
          </div>
        </Card>
        <Card>
          <h2 className="font-semibold">Semantic memory · ChromaDB</h2>
          <p className="mt-1 text-xs text-muted-foreground">{semantic.length} chunks · search hits {hits.length}</p>
          <div className="mt-3 max-h-[480px] space-y-2 overflow-auto">
            {semantic.length === 0 && <p className="text-sm text-muted-foreground">No semantic matches yet.</p>}
            {semantic.map((s) => (
              <div key={String(s.id)} className="rounded-lg border border-border p-3 text-xs">
                <p>{String(s.content)}</p>
                <p className="mt-1 font-mono text-muted-foreground">{JSON.stringify(s.metadata)}</p>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </div>
  );
}

export default function MemoryPage() {
  return (
    <Suspense fallback={<p>Loading memory…</p>}>
      <MemoryInner />
    </Suspense>
  );
}
