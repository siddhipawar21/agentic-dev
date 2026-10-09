import { API_URL } from "./utils";
import type {
  AgentEvent,
  Evaluation,
  Health,
  Project,
  Stats,
  WorkflowRun,
} from "@/types";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (res.status === 401 && typeof window !== "undefined") {
    const path = window.location.pathname;
    if (path !== "/login" && path !== "/signup" && path !== "/" && path !== "/terms" && path !== "/privacy") {
      const next = encodeURIComponent(path + window.location.search);
      window.location.href = `/login?next=${next}&error=session_expired`;
    }
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail || JSON.stringify(body);
    } catch {
      /* ignore */
    }
    throw new Error(typeof detail === "string" ? detail : "Request failed");
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => req<Health>("/health"),
  stats: () => req<Stats>("/api/stats"),
  integrations: () => req<Record<string, unknown>>("/api/integrations"),
  projects: {
    list: () => req<Project[]>("/api/projects"),
    get: (id: string) => req<Project>(`/api/projects/${id}`),
    create: (body: Partial<Project> & { user_request: string; name: string }) =>
      req<Project>("/api/projects", { method: "POST", body: JSON.stringify(body) }),
    files: (id: string) => req<{ files: { path: string; type: string; size: number }[] }>(`/api/projects/${id}/files`),
    fileContent: (id: string, path: string) =>
      req<{ path: string; content: string }>(`/api/projects/${id}/files/content?path=${encodeURIComponent(path)}`),
    downloadUrl: (id: string) => `${API_URL}/api/projects/${id}/download`,
    runs: (id: string) => req<WorkflowRun[]>(`/api/projects/${id}/runs`),
    demoStudent: () => req<Project>("/api/projects/demo/student-api", { method: "POST" }),
  },
  workflow: {
    plan: (body: { project_id: string; user_request?: string; demo_scenario?: string }) =>
      req<{ plan: Record<string, unknown>; demo_mode: boolean; identity: string[] }>("/api/workflow/plan", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    run: (body: { project_id: string; user_request?: string; max_iterations?: number; demo_scenario?: string }) =>
      req<WorkflowRun>("/api/workflow/run", { method: "POST", body: JSON.stringify(body) }),
    list: () => req<WorkflowRun[]>("/api/workflow"),
    get: (id: string) => req<WorkflowRun>(`/api/workflow/${id}`),
    status: (id: string) => req<{ status: string; phase?: string; plan_approved?: boolean; iteration_count: number; max_iterations: number; demo_mode: boolean; demo_scenario?: string; error_message: string }>(`/api/workflow/${id}/status`),
    events: (id: string) => req<AgentEvent[]>(`/api/workflow/${id}/events`),
    outputs: (id: string) => req<{ outputs: { agent: string; iteration: number; output: Record<string, unknown> }[] }>(`/api/workflow/${id}/outputs`),
    getPlan: (id: string) =>
      req<{ run_id: string; project_id: string; status: string; phase: string; plan_approved: boolean; plan: Record<string, unknown> }>(
        `/api/workflow/${id}/plan`,
      ),
    approvePlan: (id: string) => req<WorkflowRun>(`/api/workflow/${id}/plan/approve`, { method: "POST" }),
    rejectPlan: (id: string, reason?: string) =>
      req<WorkflowRun>(`/api/workflow/${id}/plan/reject`, { method: "POST", body: JSON.stringify({ reason: reason || "" }) }),
    modifyPlan: (id: string, instructions: string) =>
      req<{ plan: Record<string, unknown>; phase: string }>(`/api/workflow/${id}/plan/modify`, {
        method: "POST",
        body: JSON.stringify({ instructions }),
      }),
    preview: (id: string) => req<Record<string, unknown>>(`/api/workflow/${id}/preview/status`),
    previewStart: (id: string) => req<Record<string, unknown>>(`/api/workflow/${id}/preview/start`, { method: "POST" }),
    previewRestart: (id: string) => req<Record<string, unknown>>(`/api/workflow/${id}/preview/restart`, { method: "POST" }),
    previewStop: (id: string) => req<Record<string, unknown>>(`/api/workflow/${id}/preview/stop`, { method: "POST" }),
    cancel: (id: string) => req(`/api/workflow/${id}/cancel`, { method: "POST" }),
    diagnose: (id: string) => req<Record<string, unknown>>(`/api/workflow/${id}/diagnose`),
    retry: (id: string, stage?: string) =>
      req<WorkflowRun>(`/api/workflow/${id}/retry`, { method: "POST", body: JSON.stringify({ stage: stage || null }) }),
    streamUrl: (id: string) => `${API_URL}/api/workflow/${id}/stream`,
    artifactUrl: (id: string) => `${API_URL}/api/workflow/${id}/artifact`,
  },
  memory: {
    project: (id: string) => req<Record<string, unknown>>(`/api/memory/${id}`),
    search: (body: { query: string; project_id?: string; agent?: string; memory_type?: string }) =>
      req<{ id: string; content: string; metadata: Record<string, unknown>; relevance: number | null; store: string }[]>(
        "/api/memory/search",
        { method: "POST", body: JSON.stringify(body) },
      ),
  },
  evaluation: (runId: string) => req<Evaluation[]>(`/api/evaluation/${runId}`),
  runtime: {
    status: (id: string) => req<Record<string, unknown>>(`/api/runtime/${id}`),
    start: (id: string) => req<Record<string, unknown>>(`/api/runtime/${id}/start`, { method: "POST" }),
    stop: (id: string) => req<Record<string, unknown>>(`/api/runtime/${id}/stop`, { method: "POST" }),
    restart: (id: string) => req<Record<string, unknown>>(`/api/runtime/${id}/restart`, { method: "POST" }),
    logs: (id: string) => req<{ log: string }>(`/api/runtime/${id}/logs`),
    probe: (id: string, body: { method: string; path: string; json_body?: unknown }) =>
      req<Record<string, unknown>>(`/api/runtime/${id}/probe`, { method: "POST", body: JSON.stringify(body) }),
  },
  agents: {
    stats: () => req<Record<string, Record<string, unknown>>>("/api/agents/stats"),
  },
  memoryStatus: () => req<Record<string, unknown>>("/api/memory/status"),
  creationTools: () => req<{ tools: Array<{ name: string; configured: boolean; media: string }> }>("/api/creation/tools"),
  assistant: (body: { message: string; project_id?: string; run_id?: string }) =>
    req<{ reply: string; sources: string[]; demo_mode: boolean }>("/api/assistant/chat", {
      method: "POST",
      body: JSON.stringify(body),
    }),
};
