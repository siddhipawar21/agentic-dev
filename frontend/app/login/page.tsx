"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { fetchAuthConfig, fetchCurrentUser, googleStartUrl, type AuthConfig } from "@/lib/auth";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";

function LoginInner() {
  const router = useRouter();
  const params = useSearchParams();
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [error, setError] = useState<string | null>(params.get("error"));

  useEffect(() => {
    fetchCurrentUser().then((user) => {
      if (user) router.replace("/dashboard");
    });
    fetchAuthConfig()
      .then(setConfig)
      .catch((e) => setError(e instanceof Error ? e.message : "Could not load authentication configuration"));
  }, [router]);

  const missing = config?.missing || [];
  const ready = Boolean(config?.google_configured);

  return (
    <div className="mx-auto flex min-h-[80vh] max-w-md flex-col items-center justify-center px-4 text-center">
      <p className="font-serif text-3xl tracking-tight text-zinc-50">Aegis Forge</p>
      <p className="mt-2 text-[11px] uppercase tracking-[0.18em] text-zinc-300">
        AI software engineering command center
      </p>
      <div className="mt-8 w-full space-y-3">
        {ready ? (
          <Button className="w-full" asChild>
            <a href={googleStartUrl()}>Continue with Google</a>
          </Button>
        ) : (
          <Button className="w-full" disabled>
            Continue with Google
          </Button>
        )}
      </div>
      {!ready && config && (
        <div className="mt-6 w-full rounded-lg border border-white/15 bg-black/50 p-4 text-left text-sm text-zinc-100">
          <p className="font-medium">Google OAuth is not configured on this server.</p>
          <p className="mt-2 text-xs leading-5 text-zinc-300">
            Set these environment variables, then restart the API. Client secrets stay on the server only.
          </p>
          <ul className="mt-3 list-disc space-y-1 pl-4 font-mono text-[11px] text-zinc-200">
            {(missing.length ? missing : ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "SESSION_SECRET"]).map((name) => (
              <li key={name}>{name}</li>
            ))}
          </ul>
          <p className="mt-3 text-[11px] leading-5 text-zinc-400">
            Authorized redirect URI: {config.redirect_uri || "http://127.0.0.1:18765/api/auth/google/callback"}
          </p>
        </div>
      )}
      {error && <p className="mt-4 text-sm text-red-300">{error}</p>}
      <p className="mt-6 text-xs text-zinc-400">Workspace access requires a signed Google session. Email login is not enabled.</p>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<p className="p-8 text-sm text-muted-foreground">Loading authentication…</p>}>
      <LoginInner />
    </Suspense>
  );
}
