"use client";

import { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import { usePathname } from "next/navigation";
import { Toaster } from "sonner";
import { ThemeProvider } from "next-themes";
import { TopNav } from "./top-nav";
import { AssistantDock } from "./assistant/assistant-dock";
import { CommandPalette } from "./command-palette";
import { ActiveRunProvider, useActiveRun } from "./active-run-provider";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const CompleteShelfScene = dynamic(
  () => import("./complete-shelf-scene").then((m) => m.CompleteShelfScene),
  { ssr: false },
);

function FrameInner({ children }: { children: React.ReactNode }) {
  const [demo, setDemo] = useState(true);
  const path = usePathname();
  const command = path.startsWith("/runs/");
  const home = path === "/";
  const { volumeIndex } = useActiveRun();

  useEffect(() => {
    api.health().then((h) => setDemo(h.demo_mode)).catch(() => setDemo(true));
  }, []);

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
    <div className={cn("relative min-h-screen", home && "bg-background")}>
      {!home && <CompleteShelfScene volumeIndex={volumeIndex} />}
      <div className="relative z-20">
        <TopNav demo={demo} />
      </div>
      <main
        className={cn(
          "relative z-10",
          home
            ? "w-full px-0 py-0"
            : command
              ? "h-[calc(100vh-3.5rem)] px-0 py-0"
              : "mx-auto max-w-[1280px] px-4 py-6 md:py-8",
        )}
      >
        {children}
      </main>
      {!home && <AssistantDock />}
      <CommandPalette />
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
