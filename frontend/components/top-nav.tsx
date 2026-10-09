"use client";

import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Menu, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { ThemeToggle } from "./theme-toggle";
import { Badge } from "./ui/card";

export const NAV_LINKS = [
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

function isActive(path: string, href: string) {
  return path === href || path.startsWith(href + "/") || (href === "/command-center" && path.startsWith("/runs/"));
}

export function TopNav({
  demo,
  extra,
  landing,
  userEmail,
  authenticated = false,
}: {
  demo?: boolean;
  extra?: ReactNode;
  landing?: boolean;
  userEmail?: string;
  authenticated?: boolean;
}) {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const homeHref = "/";
  const publicLinks = [
    { href: "/terms", label: "Terms" },
    { href: "/privacy", label: "Privacy" },
    { href: "/login", label: "Sign in" },
  ];

  useEffect(() => {
    setOpen(false);
  }, [path]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
    };
  }, [open]);

  return (
    <header className="sticky top-0 z-40 border-b border-white/10 bg-[hsl(var(--background)/0.72)] backdrop-blur-xl">
      <div className="mx-auto flex h-14 min-w-0 max-w-[1600px] items-center gap-2 px-3 sm:gap-4">
        <Link href={homeHref} className="min-w-0 shrink-0 leading-tight" aria-label="Aegis Forge home">
          <span className="block truncate font-serif text-[15px] tracking-tight">Aegis Forge</span>
          <span className="hidden text-[10px] uppercase tracking-[0.14em] text-muted-foreground sm:block">
            Command center
          </span>
        </Link>
        {authenticated ? (
          <nav className="hidden min-w-0 flex-1 items-center gap-0.5 overflow-x-auto lg:flex" aria-label="Primary">
            {NAV_LINKS.map((l) => (
              <Link
                key={l.href}
                href={l.href}
                className={cn(
                  "whitespace-nowrap rounded-md px-2 py-1.5 text-[12px] uppercase tracking-[0.12em] text-muted-foreground hover:text-foreground",
                  isActive(path, l.href) && "bg-muted/70 text-foreground",
                )}
              >
                {l.label}
              </Link>
            ))}
          </nav>
        ) : (
          <nav className="hidden min-w-0 flex-1 items-center justify-end gap-1 sm:flex lg:justify-start" aria-label="Public">
            {publicLinks.map((l) => (
              <Link
                key={l.href}
                href={l.href}
                className={cn(
                  "whitespace-nowrap rounded-md px-2 py-1.5 text-[12px] uppercase tracking-[0.12em] text-muted-foreground hover:text-foreground",
                  isActive(path, l.href) && "bg-muted/70 text-foreground",
                )}
              >
                {l.label}
              </Link>
            ))}
          </nav>
        )}
        <div className="ml-auto flex min-w-0 items-center gap-2">
          {extra}
          {demo ? <Badge tone="demo">Internal demo</Badge> : null}
          {userEmail ? (
            <span className="hidden max-w-[140px] truncate text-[11px] text-muted-foreground md:inline" title={userEmail}>
              {userEmail}
            </span>
          ) : null}
          <ThemeToggle />
          <button
            type="button"
            className={cn(
              "inline-flex h-9 w-9 items-center justify-center rounded-md border border-border text-foreground",
              authenticated ? "lg:hidden" : "sm:hidden",
            )}
            aria-label={open ? "Close menu" : "Open menu"}
            aria-expanded={open}
            aria-controls="mobile-nav"
            onClick={() => setOpen((v) => !v)}
          >
            {open ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
          </button>
        </div>
      </div>
      {open && (
        <div className={authenticated ? "lg:hidden" : "sm:hidden"}>
          <button type="button" className="fixed inset-0 z-30 bg-black/50" aria-label="Close menu overlay" onClick={() => setOpen(false)} />
          <nav
            id="mobile-nav"
            className="fixed inset-x-0 top-14 z-40 max-h-[calc(100dvh-3.5rem)] overflow-y-auto overflow-x-hidden border-t border-border bg-background px-3 py-3 text-foreground"
            aria-label="Mobile"
          >
            <ul className="space-y-1">
              {(authenticated ? NAV_LINKS : publicLinks).map((l) => (
                <li key={l.href}>
                  <Link
                    href={l.href}
                    className={cn(
                      "block rounded-md px-3 py-2 text-sm uppercase tracking-[0.12em] text-muted-foreground hover:text-foreground",
                      isActive(path, l.href) && "bg-muted text-foreground",
                    )}
                    onClick={() => setOpen(false)}
                  >
                    {l.label}
                  </Link>
                </li>
              ))}
            </ul>
            {landing ? (
              <p className="mt-3 px-3 text-xs text-muted-foreground">The bookshelf is public. Workspace tools require sign-in.</p>
            ) : null}
          </nav>
        </div>
      )}
    </header>
  );
}
