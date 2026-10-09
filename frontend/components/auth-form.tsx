"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Button } from "@/components/ui/button";
import {
  fetchAuthConfig,
  fetchCurrentUser,
  googleStartUrl,
  passwordLogin,
  passwordSignup,
  type AuthConfig,
} from "@/lib/auth";
import { toast } from "sonner";
import { SiteCopyright } from "@/components/site-copyright";

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const params = useSearchParams();
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [error, setError] = useState<string | null>(params.get("error"));
  const [busy, setBusy] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");

  useEffect(() => {
    fetchCurrentUser().then((user) => {
      if (user) router.replace("/dashboard");
    });
    fetchAuthConfig()
      .then((cfg) => {
        setConfig(cfg);
        if (mode === "login" && cfg.demo_credentials?.email) {
          setEmail(cfg.demo_credentials.email);
          setPassword(cfg.demo_credentials.password);
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Could not load authentication configuration"));
  }, [router, mode]);

  const googleReady = Boolean(config?.google_configured);
  const demo = config?.demo_credentials;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "signup") {
        await passwordSignup(email, password, name);
      } else {
        await passwordLogin(email, password);
      }
      toast.success(mode === "signup" ? "Account created" : "Signed in");
      router.replace("/dashboard");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Authentication failed";
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto flex min-h-[80vh] max-w-md flex-col items-center justify-center px-4 py-10">
      <Link href={mode === "signup" ? "/signup" : "/login"} className="font-serif text-3xl tracking-tight text-zinc-50" aria-label="Aegis Forge home">
        Aegis Forge
      </Link>
      <p className="mt-2 text-center text-[11px] uppercase tracking-[0.18em] text-zinc-300">
        AI software engineering command center
      </p>
      <form className="mt-8 w-full space-y-3 text-left" onSubmit={onSubmit}>
        {mode === "signup" && (
          <label className="block text-xs text-zinc-300">
            Name
            <input
              className="mt-1 h-10 w-full rounded-md border border-white/15 bg-black/40 px-3 text-sm text-white"
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoComplete="name"
            />
          </label>
        )}
        <label className="block text-xs text-zinc-300">
          Email
          <input
            className="mt-1 h-10 w-full rounded-md border border-white/15 bg-black/40 px-3 text-sm text-white"
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoComplete="email"
          />
        </label>
        <label className="block text-xs text-zinc-300">
          Password
          <input
            className="mt-1 h-10 w-full rounded-md border border-white/15 bg-black/40 px-3 text-sm text-white"
            type="password"
            required
            minLength={8}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={mode === "signup" ? "new-password" : "current-password"}
          />
        </label>
        <Button className="w-full" type="submit" disabled={busy}>
          {busy ? "Working…" : mode === "signup" ? "Create account" : "Log in"}
        </Button>
      </form>
      {googleReady ? (
        <Button className="mt-3 w-full" variant="outline" asChild>
          <a href={googleStartUrl()}>Continue with Google</a>
        </Button>
      ) : (
        <p className="mt-4 text-center text-[11px] text-zinc-500">Google OAuth is optional and not configured on this server.</p>
      )}
      {demo && mode === "login" && (
        <div className="mt-6 w-full rounded-lg border border-white/15 bg-black/50 p-4 text-left text-sm text-zinc-100">
          <p className="font-medium">Demo credentials</p>
          <p className="mt-2 font-mono text-xs leading-6">
            Email: {demo.email}
            <br />
            Password: {demo.password}
          </p>
          <p className="mt-2 text-[11px] text-zinc-400">This local demo account is labeled as such. It is not Google authentication.</p>
        </div>
      )}
      {error && <p className="mt-4 text-center text-sm text-red-300">{error}</p>}
      <SiteCopyright className="mt-8 text-center text-[11px] text-zinc-500" />
      <p className="mt-6 text-center text-xs text-zinc-400">
        {mode === "signup" ? (
          <>
            Already have an account?{" "}
            <Link className="underline" href="/login">
              Log in
            </Link>
          </>
        ) : (
          <>
            Need an account?{" "}
            <Link className="underline" href="/signup">
              Sign up
            </Link>
          </>
        )}
      </p>
    </div>
  );
}
