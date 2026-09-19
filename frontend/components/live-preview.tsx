"use client";

import { useEffect, useState } from "react";
import { API_URL } from "@/lib/utils";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/card";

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

const SAMPLE = [
  { method: "GET", path: "/students" },
  { method: "POST", path: "/students", json_body: { student_id: "s1", name: "Ada Lovelace", email: "ada@example.com" } },
  { method: "GET", path: "/students/s1" },
  { method: "PUT", path: "/students/s1", json_body: { name: "Ada" } },
  { method: "DELETE", path: "/students/s1" },
];

export function LivePreviewPanel({ projectId }: { projectId: string }) {
  const [rt, setRt] = useState<Runtime | null>(null);
  const [tab, setTab] = useState<"preview" | "api" | "console">("preview");
  const [probe, setProbe] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    try {
      setRt((await api.runtime.status(projectId)) as Runtime);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Runtime unavailable");
    }
  }

  useEffect(() => {
    void refresh();
    const t = setInterval(() => void refresh(), 2500);
    return () => clearInterval(t);
  }, [projectId]);

  const iframeSrc = rt?.preview_url ? `${API_URL}${rt.preview_url}` : "";

  return (
    <aside className="flex h-full min-h-0 flex-col border-l border-border bg-card/80">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
        <span className="text-xs font-semibold tracking-wide">LIVE PREVIEW</span>
        <Badge tone={rt?.state === "RUNNING" ? "ok" : rt?.state === "FAILED" ? "bad" : "neutral"}>{rt?.state || "IDLE"}</Badge>
        {rt?.demo_simulated ? <Badge tone="demo">DEMO / SIMULATED</Badge> : <Badge>REAL EXECUTION</Badge>}
      </div>
      <div className="grid grid-cols-2 gap-2 border-b border-border px-3 py-2 text-[11px] text-muted-foreground">
        <div>Port {rt?.port ?? "—"}</div>
        <div>Health {rt?.health ?? "stopped"}</div>
        <div>Type {rt?.app_type ?? "—"}</div>
        <div>Updated {rt?.last_updated ? new Date(rt.last_updated).toLocaleTimeString() : "—"}</div>
      </div>
      <div className="flex flex-wrap gap-1 border-b border-border px-2 py-2">
        <Button size="sm" variant="outline" disabled={busy} onClick={async () => { setBusy(true); try { setRt(await api.runtime.start(projectId) as Runtime); } finally { setBusy(false); } }}>Start</Button>
        <Button size="sm" variant="outline" onClick={async () => setRt(await api.runtime.restart(projectId) as Runtime)}>Restart</Button>
        <Button size="sm" variant="outline" onClick={async () => setRt(await api.runtime.stop(projectId) as Runtime)}>Stop</Button>
        <Button size="sm" variant="outline" onClick={() => void refresh()}>Refresh</Button>
        {iframeSrc && (
          <Button size="sm" variant="outline" asChild>
            <a href={iframeSrc} target="_blank" rel="noreferrer">Open in new tab</a>
          </Button>
        )}
      </div>
      <div className="flex gap-1 px-2 py-2 text-xs">
        {(["preview", "api", "console"] as const).map((t) => (
          <button key={t} type="button" className={`rounded-md px-2 py-1 ${tab === t ? "bg-muted" : "text-muted-foreground"}`} onClick={() => setTab(t)}>
            {t === "api" ? "API explorer" : t === "console" ? "Console" : "Preview"}
          </button>
        ))}
      </div>
      {error && <p className="px-3 text-xs text-destructive">{error}</p>}
      {rt?.error && <p className="px-3 text-xs text-destructive">{rt.error}</p>}
      <div className="min-h-0 flex-1 overflow-hidden">
        {tab === "preview" && (
          iframeSrc && rt?.state === "RUNNING" ? (
            <iframe title="Generated application preview" src={iframeSrc} className="h-full w-full bg-background" />
          ) : (
            <div className="p-4 text-sm text-muted-foreground">
              {rt?.state === "STARTING" || rt?.state === "BUILDING"
                ? "Starting the generated application…"
                : "Preview appears after evaluation PASS when the generated app is running. This is not a static mock."}
            </div>
          )
        )}
        {tab === "api" && (
          <div className="h-full space-y-2 overflow-auto p-3 text-xs">
            <p className="text-muted-foreground">Requests go to the generated API through the platform proxy.</p>
            {SAMPLE.map((s) => (
              <Button
                key={s.method + s.path}
                size="sm"
                variant="outline"
                className="mr-2"
                onClick={async () => {
                  const res = await api.runtime.probe(projectId, s);
                  setProbe(res);
                }}
              >
                {s.method} {s.path}
              </Button>
            ))}
            {probe && (
              <pre className="mt-3 overflow-auto rounded-lg bg-black p-3 font-mono text-[11px] text-emerald-300">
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
    </aside>
  );
}
