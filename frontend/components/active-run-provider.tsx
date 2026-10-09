"use client";

import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { usePathname } from "next/navigation";
import { api } from "@/lib/api";
import type { Evaluation, Project, WorkflowRun } from "@/types";
import { volumeIndexForPhase } from "@/lib/workflow-visual";

type MemoryCounts = { episodic: number | null; semantic: number | null };

type Ctx = {
  run: WorkflowRun | null;
  project: Project | null;
  evals: Evaluation[];
  volumeIndex: number;
  memory: MemoryCounts;
  loading: boolean;
};

const ActiveRunContext = createContext<Ctx>({
  run: null,
  project: null,
  evals: [],
  volumeIndex: 0,
  memory: { episodic: null, semantic: null },
  loading: true,
});

export function useActiveRun() {
  return useContext(ActiveRunContext);
}

export function ActiveRunProvider({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const runFromPath = useMemo(() => path.match(/\/runs\/([^/]+)/)?.[1] || null, [path]);
  const [run, setRun] = useState<WorkflowRun | null>(null);
  const [project, setProject] = useState<Project | null>(null);
  const [evals, setEvals] = useState<Evaluation[]>([]);
  const [memory, setMemory] = useState<MemoryCounts>({ episodic: null, semantic: null });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (path === "/login" || path === "/signup") {
      setLoading(false);
      return;
    }
    let cancelled = false;
    async function load() {
      try {
        let id = runFromPath;
        if (!id) {
          const runs = await api.workflow.list();
          const active = runs.find((r) => ["queued", "running", "awaiting_plan_approval"].includes(r.status));
          id = active?.id || runs[0]?.id || null;
        }
        if (!id) {
          if (!cancelled) {
            setRun(null);
            setProject(null);
            setEvals([]);
            setLoading(false);
          }
          return;
        }
        const r = await api.workflow.get(id);
        if (cancelled) return;
        setRun(r);
        const [p, ev, events, view] = await Promise.all([
          api.projects.get(r.project_id).catch(() => null),
          api.evaluation(id).catch(() => []),
          api.workflow.events(id).catch(() => []),
          api.memory.project(r.project_id).catch(() => null),
        ]);
        if (cancelled) return;
        setProject(p);
        setEvals(ev);
        const memEvent = [...events].reverse().find((e) => e.event === "memory_retrieved");
        const counts = memEvent?.payload?.counts as { episodic?: number; semantic?: number } | undefined;
        if (counts && (typeof counts.episodic === "number" || typeof counts.semantic === "number")) {
          setMemory({
            episodic: typeof counts.episodic === "number" ? counts.episodic : null,
            semantic: typeof counts.semantic === "number" ? counts.semantic : null,
          });
        } else {
          const episodic = Array.isArray(view?.episodic_events) ? view!.episodic_events.length : null;
          const semantic = Array.isArray(view?.semantic) ? view!.semantic.length : null;
          setMemory({ episodic, semantic });
        }
      } catch {
        if (!cancelled) setRun(null);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    const t = setInterval(() => void load(), 4000);
    return () => {
      cancelled = true;
      clearInterval(t);
    };
  }, [runFromPath, path]);

  const volumeIndex = volumeIndexForPhase(run?.phase, run?.status);
  const value = useMemo(
    () => ({ run, project, evals, volumeIndex, memory, loading }),
    [run, project, evals, volumeIndex, memory, loading],
  );

  return <ActiveRunContext.Provider value={value}>{children}</ActiveRunContext.Provider>;
}
