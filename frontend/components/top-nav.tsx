"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import { ThemeToggle } from "./theme-toggle";
import { Badge } from "./ui/card";

const links = [
  { href: "/dashboard", label: "Dashboard" },
  { href: "/command-center", label: "Command Center" },
  { href: "/projects", label: "Projects" },
  { href: "/agents", label: "Agents" },
  { href: "/memory", label: "Memory" },
  { href: "/evaluations", label: "Evaluations" },
  { href: "/runs", label: "Runs" },
  { href: "/docs", label: "Docs" },
  { href: "/settings", label: "Settings" },
];

export function TopNav({
  demo,
  extra,
  landing,
}: {
  demo?: boolean;
  extra?: ReactNode;
  landing?: boolean;
}) {
  const path = usePathname();
  return (
    <header className="sticky top-0 z-40 border-b border-white/10 bg-[hsl(var(--background)/0.72)] backdrop-blur-xl">
      <div className="mx-auto flex h-14 max-w-[1600px] items-center gap-4 px-3">
        <Link href="/" className="shrink-0 leading-tight">
          <span className="block font-serif text-[15px] tracking-tight">Aegis Forge</span>
          <span className="hidden text-[10px] uppercase tracking-[0.14em] text-muted-foreground sm:block">
            Command center
          </span>
        </Link>
        <nav className="flex min-w-0 flex-1 items-center gap-0.5 overflow-x-auto" aria-label="Primary">
          {links.map((l) => {
            const active =
              path === l.href ||
              path.startsWith(l.href + "/") ||
              (l.href === "/command-center" && path.startsWith("/runs/"));
            return (
              <Link
                key={l.href}
                href={l.href}
                className={cn(
                  "rounded-md px-2 py-1.5 text-[12px] uppercase tracking-[0.12em] text-muted-foreground hover:text-foreground",
                  active && "bg-muted/70 text-foreground",
                )}
              >
                {l.label}
              </Link>
            );
          })}
        </nav>
        <div className="flex items-center gap-2">
          {extra}
          {demo ? <Badge tone="demo">Demo</Badge> : <Badge tone="ok">Live LLM</Badge>}
          {landing && (
            <Link href="/login" className="text-[12px] uppercase tracking-[0.12em] text-muted-foreground hover:text-foreground">
              Login
            </Link>
          )}
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
