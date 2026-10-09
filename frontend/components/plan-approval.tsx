"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/card";
import { toast } from "sonner";

type Plan = Record<string, unknown>;

function list(value: unknown): string[] {
  if (Array.isArray(value)) return value.map((v) => (typeof v === "string" ? v : JSON.stringify(v)));
  return [];
}

export function PlanApprovalOverlay({
  runId,
  plan,
  demo,
  onApproved,
}: {
  runId: string;
  plan: Plan | null;
  demo?: boolean;
  onApproved?: () => void;
}) {
  const [changes, setChanges] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [localPlan, setLocalPlan] = useState<Plan | null>(plan);

  const current = localPlan || plan;
  const backend = (current?.backend as Record<string, string>) || {};
  const frontend = (current?.frontend as Record<string, unknown>) || {};
  const database = (current?.database as Record<string, string>) || {};
  const apis = (current?.apis as Array<{ method?: string; path?: string }>) || [];

  async function approve() {
    setBusy(true);
    setError(null);
    try {
      await api.workflow.approvePlan(runId);
      toast.success("Plan approved — Coder is starting");
      onApproved?.();
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Plan approval failed";
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  }

  async function requestChanges() {
    if (!changes.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.workflow.modifyPlan(runId, changes.trim());
      setLocalPlan(updated.plan);
      setChanges("");
      toast.message("Plan revised — still awaiting approval");
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Could not modify plan";
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  }

  if (!current) {
    return (
      <div className="panel-glass p-5">
        <p className="font-serif text-xl">Awaiting plan approval</p>
        <p className="mt-2 text-sm text-muted-foreground">The Planner is still writing the structured plan.</p>
      </div>
    );
  }

  const sections: Array<[string, string]> = [
    ["Project Goal", String(current.project_goal || "")],
    ["Requirements", list(current.requirements).join("; ") || String(current.requirements || "")],
    ["Frontend", String(frontend.ui_approach || frontend.framework || "None")],
    ["Backend", String(backend.framework || "")],
    ["Database", String(database.type || backend.database || "")],
    ["Files", list(current.files).join(", ")],
    ["Tasks", list(current.tasks).join("; ")],
    ["Testing", list(current.testing).join("; ")],
    ["Evaluation", list(current.evaluation).join("; ")],
    ["Assumptions", list(current.assumptions).join("; ")],
  ];

  return (
    <div className="panel-glass max-h-[min(78vh,720px)] overflow-auto p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-[11px] uppercase tracking-[0.16em] text-[#c87046]">Plan review</p>
          <h2 className="font-serif text-2xl tracking-tight">Awaiting human approval</h2>
        </div>
        {demo ? <Badge tone="demo">DEMO / SIMULATED PLAN TEXT</Badge> : <Badge tone="ok">Live planner</Badge>}
      </div>
      <div className="mt-4 grid gap-3 text-sm">
        {sections.map(([label, value]) => (
          <div key={label}>
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">{label}</p>
            <p className="mt-1 leading-6">{value || "—"}</p>
          </div>
        ))}
        {apis.length > 0 && (
          <div>
            <p className="text-[11px] uppercase tracking-wider text-muted-foreground">APIs</p>
            <ul className="mt-1 list-disc pl-4 text-muted-foreground">
              {apis.map((a, i) => (
                <li key={i}>
                  {a.method} {a.path}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      <label className="mt-4 block text-xs font-medium">
        Request changes
        <textarea
          value={changes}
          onChange={(e) => setChanges(e.target.value)}
          rows={3}
          className="mt-1 w-full rounded-md border border-border bg-background/80 px-3 py-2 text-sm"
          placeholder="Add authentication. Use PostgreSQL instead of SQLite."
        />
      </label>
      {error && <p className="mt-2 text-sm text-destructive">{error}</p>}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button variant="outline" disabled={busy || !changes.trim()} onClick={() => void requestChanges()}>
          {busy ? "Working…" : "Request Changes"}
        </Button>
        <Button disabled={busy} onClick={() => void approve()}>
          {busy ? "Working…" : "Approve Plan"}
        </Button>
      </div>
    </div>
  );
}
