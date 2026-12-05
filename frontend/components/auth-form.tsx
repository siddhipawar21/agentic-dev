"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Button } from "@/components/ui/button";
import {
  fetchAuthConfig,
  fetchCurrentUser,
  googleStartUrl,
  passwordLogin,
  passwordSignup,
  safeNextPath,
  type AuthConfig,
} from "@/lib/auth";
import { toast } from "sonner";
import { SiteCopyright } from "@/components/site-copyright";

const ERROR_COPY: Record<string, string> = {
  google_unconfigured: "Google sign-in is not configured on this server. Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, and SESSION_SECRET.",
  invalid_state: "Google sign-in could not be verified. Try again from this page.",
  access_denied: "Google sign-in was cancelled.",
  session_expired: "Your session expired. Sign in again to continue.",
};

export function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const params = useSearchParams();
  const nextPath = safeNextPath(params.get("next"));
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [error, setError] = useState<string | null>(params.get("error"));
  const [busy, setBusy] = useState(false);
  const [googleBusy, setGoogleBusy] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");

  const errorText = useMemo(() => {
    if (!error) return null;
    return ERROR_COPY[error] || error;
  }, [error]);

  useEffect(() => {
    fetchCurrentUser()
      .then((user) => {
        if (user) router.replace(nextPath);
      })
      .catch(() => undefined);
    fetchAuthConfig()
      .then((cfg) => {
        setConfig(cfg);
        if (mode === "login" && cfg.demo_credentials?.email) {
          setEmail(cfg.demo_credentials.email);
          setPassword(cfg.demo_credentials.password);
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Could not load authentication configuration"));
  }, [router, mode, nextPath]);

  const googleReady = Boolean(config?.google_configured);
  const apiDown = Boolean(config && (config.missing || []).includes("AUTH_SERVICE"));
  const demo = config?.demo_credentials;
  const missing = (config?.missing || []).filter((item) => item.startsWith("GOOGLE") || item === "SESSION_SECRET");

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
      router.replace(nextPath);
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
      <Link
        href="/"
        className="font-serif text-3xl tracking-tight text-foreground underline-offset-4 hover:underline"
        aria-label="Aegis Forge home"
      >
        Aegis Forge
      </Link>
      <p className="mt-2 text-center text-[11px] uppercase tracking-[0.18em] text-muted-foreground">
        AI software engineering command center
      </p>
      <p className="mt-4 text-center text-sm text-muted-foreground">
        {mode === "signup"
          ? "Create an account with Google or email to open the workspace."
          : "Sign in with Google or email to continue to the workspace."}
      </p>

      {apiDown ? (
        <p className="mt-8 text-center text-sm text-destructive">
          The page could not reach the API. Start the backend, then refresh this page.
        </p>
      ) : googleReady ? (
        <Button
          className="mt-8 w-full"
          disabled={googleBusy}
          onClick={() => {
            setGoogleBusy(true);
            window.location.href = googleStartUrl(nextPath);
          }}
        >
          {googleBusy ? "Redirecting to Google…" : "Continue with Google"}
        </Button>
      ) : (
        <div className="mt-8 w-full rounded-lg border border-border bg-card p-4 text-sm text-card-foreground">
          <p className="font-medium">Google sign-in is not configured</p>
          <p className="mt-2 text-muted-foreground">
            Add these server environment variables, then restart the API:{" "}
            {(missing.length ? missing : ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "SESSION_SECRET"]).join(", ")}.
            The OAuth client redirect URI must match <code className="text-foreground">{config?.redirect_uri || "GOOGLE_REDIRECT_URI"}</code>.
          </p>
        </div>
      )}

      <p className="mt-6 text-[11px] uppercase tracking-[0.14em] text-muted-foreground">or email</p>

      <form className="mt-3 w-full space-y-3 text-left" onSubmit={onSubmit}>
        {mode === "signup" && (
          <label className="block text-xs text-muted-foreground">
            Name
            <input
              className="mt-1 h-10 w-full rounded-md border border-input bg-background px-3 text-sm text-foreground placeholder:text-muted-foreground"
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoComplete="name"
            />
          </label>
        )}
        <label className="block text-xs text-muted-foreground">
          Email
          <input
            className="mt-1 h-10 w-full rounded-md border border-input bg-background px-3 text-sm text-foreground placeholder:text-muted-foreground"
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoComplete="email"
          />
        </label>
        <label className="block text-xs text-muted-foreground">
          Password
          <input
            className="mt-1 h-10 w-full rounded-md border border-input bg-background px-3 text-sm text-foreground placeholder:text-muted-foreground"
            type="password"
            required
            minLength={8}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={mode === "signup" ? "new-password" : "current-password"}
          />
        </label>
        <Button className="w-full" type="submit" disabled={busy} variant="outline">
          {busy ? "Working…" : mode === "signup" ? "Create account" : "Log in with email"}
        </Button>
      </form>
      {demo && mode === "login" && (
        <div className="mt-6 w-full rounded-lg border border-border bg-card p-4 text-left text-sm text-card-foreground">
          <p className="font-medium">Local account</p>
          <p className="mt-2 font-mono text-xs leading-6 text-muted-foreground">
            Email: {demo.email}
            <br />
            Password: {demo.password}
          </p>
          <p className="mt-2 text-[11px] text-muted-foreground">This is not Google authentication.</p>
        </div>
      )}
      {errorText && <p className="mt-4 text-center text-sm text-destructive">{errorText}</p>}
      <p className="mt-6 text-center text-xs text-muted-foreground">
        By continuing you agree to the{" "}
        <Link className="text-foreground underline underline-offset-2" href="/terms">
          Terms & Conditions
        </Link>{" "}
        and the{" "}
        <Link className="text-foreground underline underline-offset-2" href="/privacy">
          Privacy Policy
        </Link>
        .
      </p>
      <p className="mt-4 text-center text-xs">
        <Link className="text-foreground underline underline-offset-2" href="/">
          Return to the bookshelf
        </Link>
      </p>
      <SiteCopyright className="mt-8 text-center text-[11px] text-muted-foreground" />
      <p className="mt-6 text-center text-xs text-muted-foreground">
        {mode === "signup" ? (
          <>
            Already have an account?{" "}
            <Link className="text-foreground underline" href={`/login?next=${encodeURIComponent(nextPath)}`}>
              Log in
            </Link>
          </>
        ) : (
          <>
            Need an account?{" "}
            <Link className="text-foreground underline" href={`/signup?next=${encodeURIComponent(nextPath)}`}>
              Sign up
            </Link>
          </>
        )}
      </p>
    </div>
  );
}
