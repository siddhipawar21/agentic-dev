"use client";

import { createContext, useContext, useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { Toaster } from "sonner";
import { ThemeProvider } from "next-themes";
import { TopNav } from "./top-nav";
import { AssistantDock } from "./assistant/assistant-dock";
import { CommandPalette } from "./command-palette";
import { ActiveRunProvider } from "./active-run-provider";
import { AppBackground } from "./app-background";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { fetchCurrentUser, isProtectedPath, loginUrl, type AuthUser } from "@/lib/auth";

const AuthContext = createContext<{ user: AuthUser | null | undefined }>({ user: undefined });

export function useAuth() {
  return useContext(AuthContext);
}

function FrameInner({ children }: { children: React.ReactNode }) {
  const [demo, setDemo] = useState(false);
  const [user, setUser] = useState<AuthUser | null | undefined>(undefined);
  const path = usePathname();
  const router = useRouter();
  const command = path.startsWith("/runs/");
  const home = path === "/";
  const authPage = path === "/login" || path === "/signup";
  const legal = path === "/terms" || path === "/privacy";
  const app = !home && !authPage && !legal;

  useEffect(() => {
    api.health().then((h) => setDemo(h.demo_mode)).catch(() => setDemo(false));
  }, []);

  useEffect(() => {
    fetchCurrentUser()
      .then(setUser)
      .catch(() => setUser(null));
  }, [path]);

  useEffect(() => {
    if (user === undefined) return;
    if (isProtectedPath(path) && !user) {
      router.replace(loginUrl(`${path}${window.location.search}`));
    }
    if (authPage && user) {
      const next = new URLSearchParams(window.location.search).get("next");
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard");
    }
  }, [path, router, user, authPage]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "n" && (e.metaKey || e.ctrlKey) && !e.shiftKey) {
        if (!user) return;
        e.preventDefault();
        window.location.href = "/projects/new";
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [user]);

  return (
    <AuthContext.Provider value={{ user }}>
      <div className={cn("relative min-h-screen bg-background text-foreground")}>
        {!home && <AppBackground />}
        <div className="relative z-20">
          <TopNav demo={demo} landing={home} userEmail={user?.email} authenticated={Boolean(user)} />
        </div>
        <main
          className={cn(
            "relative z-10 min-w-0 w-full",
            home || authPage
              ? "w-full px-0 py-0"
              : command
                ? "h-[calc(100vh-3.5rem)] overflow-x-clip px-0 py-0"
                : "mx-auto max-w-[1100px] px-4 py-8",
          )}
        >
          {children}
        </main>
        {app && user && <AssistantDock />}
        {app && user && <CommandPalette />}
        <Toaster richColors position="top-right" toastOptions={{ classNames: { toast: "border-border bg-card text-card-foreground" } }} />
      </div>
    </AuthContext.Provider>
  );
}

export function AppFrame({ children }: { children: React.ReactNode }) {
  return (
    <ThemeProvider attribute="class" defaultTheme="dark" enableSystem storageKey="aegis-theme" disableTransitionOnChange>
      <ActiveRunProvider>
        <FrameInner>{children}</FrameInner>
      </ActiveRunProvider>
    </ThemeProvider>
  );
}

export { notify } from "@/lib/notify";
