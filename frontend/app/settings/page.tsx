"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { resolveProviderStatus } from "@/lib/provider-status";
import { API_URL } from "@/lib/utils";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/card";
import { ThemeSelector } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import { logoutSession } from "@/lib/auth";

const LANDING_KEY = "aegis-forge-landing";

export default function SettingsPage() {
  const router = useRouter();
  const [health, setHealth] = useState<Record<string, unknown> | null>(null);
  const [integ, setInteg] = useState<Record<string, unknown> | null>(null);
  const [memory, setMemory] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const [landing, setLanding] = useState("dashboard");
  const [savedLanding, setSavedLanding] = useState("dashboard");

  useEffect(() => {
    const stored = window.localStorage.getItem(LANDING_KEY) || "dashboard";
    setLanding(stored);
    setSavedLanding(stored);
    api.health().then((h) => setHealth(h as unknown as Record<string, unknown>)).catch((e) => setError(e instanceof Error ? e.message : "Backend health check failed."));
    api.integrations().then(setInteg).catch(() => setInteg({ message: "Integrations unavailable" }));
    api.memoryStatus().then(setMemory).catch(() => setMemory(null));
  }, []);

  const apiPort = (() => {
    try {
      return new URL(API_URL).port;
    } catch {
      return "";
    }
  })();
  const backendPort = health?.backend_port != null ? String(health.backend_port) : "";
  const portsMatch = !backendPort || !apiPort || apiPort === backendPort;
  const providerStatus = resolveProviderStatus(health, integ, error);

  return (
    <div className="space-y-8">
      <div>
        <p className="text-[11px] uppercase tracking-[0.18em] text-muted-foreground">Configuration</p>
        <h1 className="mt-1 font-serif text-3xl">Settings</h1>
        <p className="mt-2 max-w-3xl text-sm text-muted-foreground">
          Provider credentials stay in the server environment. This page shows status, not secret values.
        </p>
      </div>
      {error && (
        <p className="rounded-lg border border-destructive/40 p-3 text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">General</h2>
        <div className="grid gap-4 md:grid-cols-2">
          <Card>
            <h3 className="font-semibold">Theme</h3>
            <p className="mt-2 text-sm text-muted-foreground">Light, dark, and system apply immediately in this browser.</p>
            <div className="mt-3">
              <ThemeSelector />
            </div>
          </Card>
          <Card>
            <h3 className="font-semibold">Default landing page</h3>
            <p className="mt-2 text-sm text-muted-foreground">Stored in this browser only. {landing === savedLanding ? "Saved." : "Unsaved change."}</p>
            <label className="mt-3 block text-sm">
              Open after sign-in
              <select value={landing} onChange={(event) => setLanding(event.target.value)} className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3">
                <option value="dashboard">Dashboard</option>
                <option value="projects">Project history</option>
              </select>
            </label>
            <Button
              className="mt-3"
              size="sm"
              disabled={landing === savedLanding}
              onClick={() => {
                window.localStorage.setItem(LANDING_KEY, landing);
                setSavedLanding(landing);
                toast.success("Landing preference saved in this browser.");
              }}
            >
              Save landing preference
            </Button>
          </Card>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">AI providers</h2>
        <Card>
          <p className="text-sm">Provider: {providerStatus.provider}</p>
          <p className="mt-1 text-sm">Model: {providerStatus.model}</p>
          <p className="mt-2 text-xs text-muted-foreground">{providerStatus.message}</p>
          <div className="mt-3">
            {providerStatus.configured ? <Badge tone="ok">Configured</Badge> : <Badge tone="warn">Not configured</Badge>}
          </div>
          <p className="mt-3 text-xs text-muted-foreground">
            Keys are read from the server environment. Timeouts and retry limits are server settings: LLM request, agent stage, and workflow deadlines.
          </p>
        </Card>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Workflow, runtime, and memory</h2>
        <div className="grid gap-4 md:grid-cols-2">
          <Card>
            <h3 className="font-semibold">Workflow</h3>
            <p className="mt-2 text-sm text-muted-foreground">
              Runs move through persisted states. A failed, timed-out, or interrupted run can be retried or resumed. A cancelled run stays closed; continue the project to start a new iteration.
            </p>
          </Card>
          <Card>
            <h3 className="font-semibold">Runtime and preview</h3>
            <p className="mt-2 text-sm text-muted-foreground">
              Preview becomes available only after a readiness check. Isolation: {String(health?.isolation_mode || "Not recorded")}.
            </p>
          </Card>
          <Card>
            <h3 className="font-semibold">Memory</h3>
            <p className="mt-2 text-sm">Mode: {String(health?.memory_storage_mode || "local")}</p>
            <p className="mt-1 text-xs text-muted-foreground">
              SQLite {String((memory?.sqlite as { connected?: boolean } | undefined)?.connected ?? health?.sqlite_connected)} · Chroma{" "}
              {String((memory?.chromadb as { connected?: boolean } | undefined)?.connected ?? health?.chroma_connected)}
            </p>
          </Card>
          <Card>
            <h3 className="font-semibold">Security</h3>
            <p className="mt-2 text-sm text-muted-foreground">Authentication required: {String(health?.auth_required ?? "Not recorded")}. Sessions are httpOnly cookies. Signing out clears this browser session.</p>
            <Button
              className="mt-3"
              variant="outline"
              size="sm"
              disabled={signingOut}
              onClick={async () => {
                setSigningOut(true);
                try {
                  await logoutSession();
                  toast.success("Signed out.");
                  router.replace("/");
                } catch (e) {
                  toast.error(e instanceof Error ? e.message : "Could not sign out.");
                } finally {
                  setSigningOut(false);
                }
              }}
            >
              {signingOut ? "Signing out…" : "Sign out"}
            </Button>
          </Card>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Diagnostics</h2>
        <Card>
          <p className="text-sm">Frontend API: {API_URL || "this site, proxied to the local backend"}</p>
          <p className="mt-1 text-sm">Backend port reported by health: {backendPort || "Not recorded"}</p>
          <p className={`mt-2 text-sm ${portsMatch ? "text-muted-foreground" : "text-destructive"}`}>
            {portsMatch
              ? "Frontend and backend ports agree, or the backend has not reported a port yet."
              : `Port mismatch. The browser is using ${apiPort} while the backend reports ${backendPort}. Use one backend process.`}
          </p>
          <p className="mt-2 text-xs text-muted-foreground">Version {String(health?.version || "Not recorded")}. Health does not include credentials.</p>
        </Card>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">About</h2>
        <Card>
          <p className="text-sm">Aegis Forge keeps planning, coding, testing, review, evaluation, and preview on one project record so work can continue across sessions.</p>
          <p className="mt-2 text-xs text-muted-foreground">
            GitHub {JSON.stringify(integ?.github || { status: "Not recorded" })} · Docker {JSON.stringify(integ?.docker || { status: "Not recorded" })}
          </p>
        </Card>
      </section>
    </div>
  );
}
