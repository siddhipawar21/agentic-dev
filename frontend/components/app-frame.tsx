"use client";

import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { Toaster, toast } from "sonner";
import { ThemeProvider } from "next-themes";
import { TopNav } from "./top-nav";
import { AssistantDock } from "./assistant/assistant-dock";
import { WallpaperScene } from "./wallpaper-scene";
import { CommandPalette } from "./command-palette";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

export function AppFrame({ children }: { children: React.ReactNode }) {
  const [demo, setDemo] = useState(true);
  const path = usePathname();
  const command = path.startsWith("/runs/");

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
    <ThemeProvider attribute="class" defaultTheme="dark" enableSystem storageKey="aegis-theme">
      <div className="relative min-h-screen">
        <WallpaperScene />
        <TopNav demo={demo} />
        <main className={cn("relative", command ? "h-[calc(100vh-3.5rem)] px-0 py-0" : "mx-auto max-w-[1200px] px-4 py-8")}>
          {children}
        </main>
        <AssistantDock />
        <CommandPalette />
        <Toaster richColors position="top-right" />
      </div>
    </ThemeProvider>
  );
}

export function notify(event: string) {
  const map: Record<string, () => void> = {
    workflow_started: () => toast.message("Workflow started"),
    planner_completed: () => toast.success("Planner completed"),
    coder_completed: () => toast.success("Coder wrote files"),
    test_completed: () => toast.message("Tests completed"),
    review_completed: () => toast.success("Review completed"),
    evaluation_completed: () => toast.message("Evaluation completed"),
    workflow_completed: () => toast.success("Workflow completed"),
    workflow_failed: () => toast.error("Workflow failed"),
    reexecution_started: () => toast.message("Re-execution started"),
    memory_retrieved: () => toast.message("Memory retrieved"),
  };
  map[event]?.();
}
