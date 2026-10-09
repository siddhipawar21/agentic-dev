"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { API_URL } from "@/lib/utils";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { toast } from "sonner";
import { Badge } from "@/components/ui/card";
import {
  previewIsBlocked,
  previewIsReady,
  previewIsStarting,
  previewUnavailableCopy,
} from "@/lib/workflow-visual";

type Runtime = {
  state: string;
  app_type?: string;
  port?: number | null;
  health?: string;
  preview_url?: string | null;
  open_path?: string;
  isolation?: string | null;
  logs?: string;
  last_updated?: string | null;
  error?: string;
  demo_simulated?: boolean;
};

const DEFAULT_ENDPOINTS = [
  { method: "GET", path: "/students" },
  { method: "POST", path: "/students" },
  { method: "GET", path: "/students/{id}" },
  { method: "PUT", path: "/students/{id}" },
  { method: "DELETE", path: "/students/{id}" },
  { method: "GET", path: "/health" },
];

export function LivePreviewPanel({
  projectId,
  phase,
  status,
  plannedApis,
}: {
  projectId: string;
  phase?: string | null;
  status?: string | null;
  plannedApis?: Array<{ method?: string; path?: string }>;
}) {
  const [rt, setRt] = useState<Runtime | null>(null);
  const [tab, setTab] = useState<"preview" | "api" | "console">("preview");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [method, setMethod] = useState("GET");
  const [path, setPath] = useState("/health");
  const [body, setBody] = useState("");
  const [headers, setHeaders] = useState('{"Content-Type": "application/json"}');
  const [probe, setProbe] = useState<Record<string, unknown> | null>(null);
  const [elapsed, setElapsed] = useState<number | null>(null);

  const allowed = previewIsReady(phase, status);
  const starting = previewIsStarting(phase, status);
  const blocked = previewIsBlocked(phase, status);
  const endpoints = plannedApis && plannedApis.length > 0 ? plannedApis : DEFAULT_ENDPOINTS;
  const isApi = ["fastapi", "flask", "python"].includes(rt?.app_type || "");

  const refresh = useCallback(async () => {
    if (!allowed && !starting) return;
    try {
      setRt((await api.runtime.status(projectId)) as Runtime);
      setError(null);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Runtime unavailable";
      if (msg.toLowerCase().includes("no generated files")) {
        setError(previewUnavailableCopy(phase, status));
      } else {
        setError(msg);
      }
    }
  }, [allowed, starting, projectId, phase, status]);

  useEffect(() => {
    if (!allowed && !starting) {
      setRt(null);
      return;
    }
    void refresh();
    const t = setInterval(() => void refresh(), 4000);
    return () => clearInterval(t);
  }, [projectId, allowed, starting, refresh]);

  useEffect(() => {
    if (isApi) setTab("api");
  }, [isApi]);

  const iframeSrc = rt?.preview_url ? `${API_URL}${rt.preview_url}` : "";
  const copy = previewUnavailableCopy(phase, status);

  const statusCode = useMemo(() => {
    const raw = probe?.status ?? probe?.status_code;
    return typeof raw === "number" ? raw : null;
  }, [probe]);

  return (
    <aside className="flex h-full min-h-0 flex-col border-l border-border/60 bg-card/55 backdrop-blur-md">
      <div className="flex flex-wrap items-center gap-2 border-b border-border/60 px-3 py-2">
        <span className="text-[11px] font-semibold uppercase tracking-[0.14em]">Live preview</span>
        <Badge tone={rt?.state === "RUNNING" ? "ok" : rt?.state === "FAILED" ? "bad" : "neutral"}>
          {allowed ? rt?.state || "IDLE" : "UNAVAILABLE"}
        </Badge>
        {rt?.demo_simulated ? <Badge tone="demo">DEMO / SIMULATED</Badge> : allowed ? <Badge>REAL EXECUTION</Badge> : null}
      </div>
      {blocked && !starting && (
        <div className="flex-1 p-4 text-sm leading-6 text-muted-foreground">{copy}</div>
      )}
      {starting && (!rt || rt.state === "STARTING" || rt.state === "BUILDING") && (
        <div className="p-4 text-sm text-muted-foreground">Starting application…</div>
      )}
      {allowed && (
        <>
          <div className="grid grid-cols-2 gap-2 border-b border-border/60 px-3 py-2 text-[11px] text-muted-foreground">
            <div>Port {rt?.port ?? "—"}</div>
            <div>Health {rt?.health ?? "stopped"}</div>
            <div>Type {rt?.app_type ?? "—"}</div>
            <div>Updated {rt?.last_updated ? new Date(rt.last_updated).toLocaleTimeString() : "—"}</div>
          </div>
          <div className="flex flex-wrap gap-1 border-b border-border/60 px-2 py-2">
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  setRt((await api.runtime.start(projectId)) as Runtime);
                  toast.success("Preview start requested");
                } catch (e) {
                  toast.error(e instanceof Error ? e.message : "Preview failed to start");
                } finally {
                  setBusy(false);
                }
              }}
            >
              {busy ? "Working…" : "Start"}
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  setRt((await api.runtime.restart(projectId)) as Runtime);
                  toast.success("Preview restart requested");
                } catch (e) {
                  toast.error(e instanceof Error ? e.message : "Preview restart failed");
                } finally {
                  setBusy(false);
                }
              }}
            >
              Restart
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  setRt((await api.runtime.stop(projectId)) as Runtime);
                  toast.success("Preview stopped");
                } catch (e) {
                  toast.error(e instanceof Error ? e.message : "Could not stop preview");
                } finally {
                  setBusy(false);
                }
              }}
            >
              Stop
            </Button>
            {iframeSrc && (
              <Button size="sm" variant="outline" asChild>
                <a href={iframeSrc} target="_blank" rel="noreferrer">
                  Open
                </a>
              </Button>
            )}
          </div>
          <div className="flex gap-1 px-2 py-2 text-xs">
            {(["preview", "api", "console"] as const).map((t) => (
              <button
                key={t}
                type="button"
                className={`rounded-md px-2 py-1 ${tab === t ? "bg-muted" : "text-muted-foreground"}`}
                onClick={() => setTab(t)}
              >
                {t === "api" ? "API explorer" : t === "console" ? "Console" : "Preview"}
              </button>
            ))}
          </div>
          {error && <p className="px-3 text-xs text-muted-foreground">{error}</p>}
          <div className="min-h-0 flex-1 overflow-hidden">
            {tab === "preview" &&
              (iframeSrc && rt?.state === "RUNNING" ? (
                <iframe title="Generated application preview" src={iframeSrc} className="h-full w-full bg-background" />
              ) : (
                <div className="p-4 text-sm text-muted-foreground">
                  {rt?.state === "STARTING" || rt?.state === "BUILDING" ? "Starting application…" : copy}
                </div>
              ))}
            {tab === "api" && (
              <div className="h-full space-y-2 overflow-auto p-3 text-xs">
                <p className="text-muted-foreground">Requests go to the generated application through the platform proxy. No static responses.</p>
                <div className="flex flex-wrap gap-1">
                  {endpoints.map((s) => (
                    <Button
                      key={`${s.method}-${s.path}`}
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        setMethod(s.method || "GET");
                        setPath(s.path || "/");
                        if (s.method === "POST") {
                          setBody(JSON.stringify({ student_id: "s1", name: "Ada Lovelace", email: "ada@example.com" }, null, 2));
                        } else if (s.method === "PUT") {
                          setBody(JSON.stringify({ name: "Ada" }, null, 2));
                        } else {
                          setBody("");
                        }
                      }}
                    >
                      {s.method} {s.path}
                    </Button>
                  ))}
                </div>
                <div className="grid grid-cols-[88px_1fr] gap-2">
                  <select className="h-8 rounded-md border border-border bg-background px-1" value={method} onChange={(e) => setMethod(e.target.value)} aria-label="HTTP method">
                    {["GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => (
                      <option key={m}>{m}</option>
                    ))}
                  </select>
                  <input className="h-8 rounded-md border border-border bg-background px-2" value={path} onChange={(e) => setPath(e.target.value)} aria-label="Path" />
                </div>
                <textarea className="h-20 w-full rounded-md border border-border bg-background p-2 font-mono" value={headers} onChange={(e) => setHeaders(e.target.value)} aria-label="Headers" />
                <textarea className="h-24 w-full rounded-md border border-border bg-background p-2 font-mono" value={body} onChange={(e) => setBody(e.target.value)} aria-label="Request body" />
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={async () => {
                    const started = performance.now();
                    let json_body: unknown;
                    try {
                      json_body = body.trim() ? JSON.parse(body) : undefined;
                    } catch {
                      json_body = body;
                    }
                    setBusy(true);
                    try {
                      const res = await api.runtime.probe(projectId, { method, path: path.replace("{id}", "s1"), json_body });
                      setElapsed(Math.round(performance.now() - started));
                      setProbe(res);
                    } catch (e) {
                      toast.error(e instanceof Error ? e.message : "API request failed");
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  Send
                </Button>
                {(statusCode !== null || elapsed !== null) && (
                  <p>
                    HTTP {statusCode ?? "—"} · {elapsed ?? "—"} ms
                  </p>
                )}
                {probe && (
                  <pre className="mt-2 overflow-auto rounded-lg bg-black p-3 font-mono text-[11px] text-emerald-300">
                    {JSON.stringify(probe, null, 2)}
                  </pre>
                )}
              </div>
            )}
            {tab === "console" && (
              <pre className="h-full overflow-auto bg-black p-3 font-mono text-[11px] text-emerald-300">
                {(rt?.logs || "No runtime logs yet.").slice(-8000)}
              </pre>
            )}
          </div>
        </>
      )}
    </aside>
  );
}
