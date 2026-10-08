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
import { isPublicPath, readDemoAuth } from "@/lib/demo-auth";

function FrameInner({ children }: { children: React.ReactNode }) {
  const [demo, setDemo] = useState(true);
  const [authed, setAuthed] = useState<boolean | null>(null);
  const path = usePathname();
  const router = useRouter();
  const command = path.startsWith("/runs/");
  const home = path === "/";
  const login = path === "/login";
  const app = !home && !login;

  useEffect(() => {
    api.health().then((h) => setDemo(h.demo_mode)).catch(() => setDemo(true));
  }, []);

  useEffect(() => {
    const sync = () => setAuthed(Boolean(readDemoAuth()));
    sync();
    window.addEventListener("aegis-demo-auth", sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener("aegis-demo-auth", sync);
      window.removeEventListener("storage", sync);
    };
  }, []);

  useEffect(() => {
    if (authed === null) return;
    if (!isPublicPath(path) && !authed) router.replace("/login");
    if (login && authed) router.replace("/dashboard");
  }, [path, router, authed, login]);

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
          <TopNav demo={demo} landing={home} />
        </div>
      )}
      <main
        className={cn(
          "relative z-10",
          home || login
            ? "w-full px-0 py-0"
            : command
              ? "h-[calc(100vh-3.5rem)] px-0 py-0"
              : "mx-auto max-w-[1100px] px-4 py-8",
        )}
      >
        {children}
      </main>
      {app && <AssistantDock />}
      {app && <CommandPalette />}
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
