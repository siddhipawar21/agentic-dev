"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/card";
import { ThemeSelector } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import { logoutSession } from "@/lib/auth";
import { useRouter } from "next/navigation";
import { toast } from "sonner";

export default function SettingsPage() {
  const router = useRouter();
  const [health, setHealth] = useState<Record<string, unknown> | null>(null);
  const [integ, setInteg] = useState<Record<string, unknown> | null>(null);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    api.health().then((h) => setHealth(h as unknown as Record<string, unknown>)).catch(() => setHealth(null));
    api.integrations().then(setInteg).catch(() => setInteg({ message: "Integrations unavailable" }));
  }, []);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Settings</h1>
      <p className="text-sm text-muted-foreground">
        API keys are never stored in frontend source. Configure them in <code>.env</code> on the server.
      </p>
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <h2 className="font-semibold">Session</h2>
          <p className="mt-2 text-sm text-muted-foreground">Google OAuth session is httpOnly and stored by the API. Secrets never enter the browser bundle.</p>
          <Button
            className="mt-3"
            variant="outline"
            size="sm"
            disabled={signingOut}
            onClick={async () => {
              setSigningOut(true);
              try {
                await logoutSession();
                toast.success("Signed out successfully");
                router.replace("/login");
              } catch {
                toast.error("Could not sign out. Check your connection and retry.");
              } finally {
                setSigningOut(false);
              }
            }}
          >
            {signingOut ? "Signing out…" : "Sign out"}
          </Button>
        </Card>
        <Card>
          <h2 className="font-semibold">Theme</h2>
          <p className="mt-2 text-sm text-muted-foreground">
            Light, dark, and system apply to application chrome. Dark is the primary professional environment. The 3D shelf appears only on the landing page.
          </p>
          <div className="mt-3">
            <ThemeSelector />
          </div>
        </Card>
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
          <h2 className="font-semibold">Memory storage</h2>
          <p className="mt-2 text-sm">MEMORY_STORAGE_MODE=local keeps SQLite and ChromaDB on this machine. Cloud mode is reserved and not claimed as active.</p>
          <p className="mt-2 text-xs text-muted-foreground">{String(health?.memory_storage_mode || "local")}</p>
        </Card>
        <Card>
          <h2 className="font-semibold">Voice</h2>
          <p className="mt-2 text-sm">Browser Web Speech API. Swap in an external STT/TTS provider later without changing the assistant contract.</p>
        </Card>
        <Card>
          <h2 className="font-semibold">Real vs demo mode</h2>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">
            Live work requires OPENAI_API_KEY and DEMO_MODE=false. Tester still runs real pytest. Isolation is Docker when
            available; otherwise Restricted Local Mode is labeled honestly.
          </p>
          {health?.demo_mode ? <Badge tone="demo">Currently DEMO MODE</Badge> : <Badge tone="ok">Currently REAL MODE</Badge>}
        </Card>
      </div>
    </div>
  );
}
