"use client";

import { useEffect, useState } from "react";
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
import { fetchCurrentUser, isPublicPath, type AuthUser } from "@/lib/auth";

function FrameInner({ children }: { children: React.ReactNode }) {
  const [demo, setDemo] = useState(false);
  const [user, setUser] = useState<AuthUser | null | undefined>(undefined);
  const path = usePathname();
  const router = useRouter();
  const command = path.startsWith("/runs/");
  const home = path === "/";
  const login = path === "/login" || path === "/signup";
  const app = !home && !login;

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
    if (!isPublicPath(path) && !user) router.replace("/login");
    if (login && user) router.replace("/dashboard");
  }, [path, router, user, login]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "n" && (e.metaKey || e.ctrlKey) && !e.shiftKey) {
        e.preventDefault();
        window.location.href = "/projects/new";
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className={cn("relative min-h-screen", home ? "bg-black" : "bg-background")}>
      {!home && <AppBackground />}
      {!login && (
        <div className="relative z-20">
          <TopNav demo={demo} landing={home} userEmail={user?.email} authenticated={Boolean(user)} />
        </div>
      )}
      <main
        className={cn(
          "relative z-10 min-w-0 w-full",
          home || login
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
      <Toaster richColors position="top-right" />
    </div>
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
