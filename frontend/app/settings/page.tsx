"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/card";

export default function SettingsPage() {
  const [health, setHealth] = useState<Record<string, unknown> | null>(null);
  const [integ, setInteg] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    api.health().then((h) => setHealth(h as unknown as Record<string, unknown>));
    api.integrations().then(setInteg);
  }, []);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Settings</h1>
      <p className="text-sm text-muted-foreground">
        API keys are never stored in frontend source. Configure them in <code>.env</code> on the server.
      </p>
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <h2 className="font-semibold">LLM provider</h2>
          <p className="mt-2 text-sm">OpenAI via OPENAI_API_KEY and MODEL_NAME.</p>
          {health?.demo_mode ? <Badge tone="demo">DEMO MODE</Badge> : <Badge tone="ok">Configured</Badge>}
          <p className="mt-2 text-xs text-muted-foreground">{String(health?.llm_message || "")}</p>
        </Card>
        <Card>
          <h2 className="font-semibold">GitHub</h2>
          <p className="mt-2 text-sm">{JSON.stringify((integ?.github as object) || { message: "loading" })}</p>
        </Card>
        <Card>
          <h2 className="font-semibold">Docker</h2>
          <p className="mt-2 text-sm">{JSON.stringify((integ?.docker as object) || { message: "loading" })}</p>
        </Card>
        <Card>
          <h2 className="font-semibold">Memory & evaluation</h2>
          <p className="mt-2 text-sm">SQLite + ChromaDB paths and MAX_ITERATIONS are environment-driven. Evaluation scores stay “Not measured” unless an evaluator emits a number.</p>
        </Card>
        <Card>
          <h2 className="font-semibold">Voice</h2>
          <p className="mt-2 text-sm">Browser Web Speech API. Swap in an external STT/TTS provider later without changing the assistant contract.</p>
        </Card>
        <Card>
          <h2 className="font-semibold">Theme & notifications</h2>
          <p className="mt-2 text-sm">Use the header toggle. Toasts fire from live workflow events. Keyboard: Ctrl/Cmd+N starts a new project.</p>
        </Card>
      </div>
    </div>
  );
}
