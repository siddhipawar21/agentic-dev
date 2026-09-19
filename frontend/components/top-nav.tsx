"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  BookOpen,
  Bot,
  Brain,
  FolderGit2,
  LayoutDashboard,
  Settings,
  ShieldCheck,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { ThemeToggle } from "./theme-toggle";
import { Badge } from "./ui/card";

const links = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/projects", label: "Projects", icon: FolderGit2 },
  { href: "/agents", label: "Agents", icon: Bot },
  { href: "/memory", label: "Memory", icon: Brain },
  { href: "/evaluations", label: "Evaluations", icon: ShieldCheck },
  { href: "/runs", label: "Runs", icon: Activity },
  { href: "/docs", label: "Docs", icon: BookOpen },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function TopNav({
  demo,
  extra,
}: {
  demo?: boolean;
  extra?: ReactNode;
}) {
  const path = usePathname();
  return (
    <header className="sticky top-0 z-40 border-b border-border/70 bg-background/85 backdrop-blur-md">
      <div className="mx-auto flex h-14 max-w-[1600px] items-center gap-4 px-3">
        <Link href="/" className="shrink-0 text-sm font-semibold tracking-tight">
          Aegis Forge
        </Link>
        <nav className="flex min-w-0 flex-1 items-center gap-0.5 overflow-x-auto" aria-label="Primary">
          {links.map((l) => {
            const active = path === l.href || path.startsWith(l.href + "/");
            const Icon = l.icon;
            return (
              <Link
                key={l.href}
                href={l.href}
                className={cn(
                  "flex items-center gap-1.5 rounded-md px-2 py-1.5 text-[13px] text-muted-foreground hover:text-foreground",
                  active && "bg-muted text-foreground",
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                <span className="hidden lg:inline">{l.label}</span>
              </Link>
            );
          })}
        </nav>
        <div className="flex items-center gap-2">
          {extra}
          {demo ? <Badge tone="demo">Demo</Badge> : <Badge tone="ok">Live LLM</Badge>}
          <ThemeToggle />
          <span className="hidden text-[13px] text-muted-foreground sm:inline">Siddhi</span>
        </div>
      </div>
    </header>
  );
}
