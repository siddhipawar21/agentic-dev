"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useTheme } from "next-themes";

const COMMANDS = [
  { id: "new", label: "New Project", href: "/projects/new" },
  { id: "cc", label: "Command Center", href: "/command-center" },
  { id: "dash", label: "Dashboard", href: "/dashboard" },
  { id: "runs", label: "Start / open runs", href: "/runs" },
  { id: "preview", label: "Open Preview", href: "/runs" },
  { id: "memory", label: "Open Memory", href: "/memory" },
  { id: "eval", label: "Open Evaluation", href: "/evaluations" },
  { id: "agents", label: "Open Agents", href: "/agents" },
  { id: "settings", label: "Open Settings", href: "/settings" },
  { id: "docs", label: "Open Docs", href: "/docs" },
  { id: "projects", label: "Open Projects", href: "/projects" },
];

export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const router = useRouter();
  const { setTheme } = useTheme();
  const filtered = useMemo(
    () => COMMANDS.filter((c) => c.label.toLowerCase().includes(q.toLowerCase())),
    [q],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((v) => !v);
      }
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[80] flex items-start justify-center bg-background/60 pt-28 backdrop-blur-sm" onClick={() => setOpen(false)}>
      <div className="w-[min(92vw,480px)] overflow-hidden rounded-xl border border-border bg-card shadow-glass" onClick={(e) => e.stopPropagation()}>
        <input
          autoFocus
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search commands…"
          className="h-12 w-full border-b border-border bg-transparent px-4 text-sm outline-none"
          aria-label="Command palette"
        />
        <ul className="max-h-72 overflow-auto p-2 text-sm">
          {filtered.length === 0 && <li className="px-3 py-2 text-muted-foreground">No matching commands.</li>}
          {filtered.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                className="w-full rounded-md px-3 py-2 text-left hover:bg-muted"
                onClick={() => {
                  router.push(c.href);
                  setOpen(false);
                }}
              >
                {c.label}
              </button>
            </li>
          ))}
          <li>
            <button type="button" className="w-full rounded-md px-3 py-2 text-left hover:bg-muted" onClick={() => { setTheme("dark"); setOpen(false); }}>
              Theme: Dark
            </button>
          </li>
          <li>
            <button type="button" className="w-full rounded-md px-3 py-2 text-left hover:bg-muted" onClick={() => { setTheme("light"); setOpen(false); }}>
              Theme: Light
            </button>
          </li>
          <li>
            <button type="button" className="w-full rounded-md px-3 py-2 text-left hover:bg-muted" onClick={() => { setTheme("system"); setOpen(false); }}>
              Theme: System
            </button>
          </li>
        </ul>
      </div>
    </div>
  );
}
