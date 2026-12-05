"use client";

import { useMemo, useState } from "react";
import { Button } from "@/components/ui/button";

type FileItem = { path: string; type: string; size: number };

export function FileExplorer({
  files,
  onOpen,
  active,
}: {
  files: FileItem[];
  onOpen: (path: string) => void;
  active?: string;
}) {
  const [q, setQ] = useState("");
  const tree = useMemo(() => files.filter((f) => f.type === "file" && f.path.toLowerCase().includes(q.toLowerCase())), [files, q]);
  return (
    <div className="flex h-full min-h-0 flex-col">
      <input
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Search files"
        className="m-2 h-8 rounded-md border border-border bg-background px-2 text-xs"
        aria-label="Search generated files"
      />
      <ul className="min-h-0 flex-1 overflow-auto px-2 pb-2 font-mono text-[11px]">
        {tree.length === 0 && <li className="text-muted-foreground">No generated files on disk yet.</li>}
        {tree.map((f) => (
          <li key={f.path}>
            <button
              type="button"
              onClick={() => onOpen(f.path)}
              className={`w-full break-all rounded px-1 py-0.5 text-left ${active === f.path ? "bg-muted font-medium" : "hover:bg-muted/60"}`}
            >
              {f.path}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function CodeViewer({
  path,
  content,
}: {
  path?: string;
  content?: string;
}) {
  if (!path) {
    return <p className="p-4 text-sm text-muted-foreground">Select a file from the explorer.</p>;
  }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between border-b border-border px-3 py-2 text-xs">
        <span className="font-mono">{path}</span>
        <div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={() => content && navigator.clipboard.writeText(content)}>
            Copy
          </Button>
        </div>
      </div>
      <pre className="min-h-0 min-w-0 flex-1 overflow-auto bg-muted/40 p-3 font-mono text-[12px] leading-5">{content || ""}</pre>
    </div>
  );
}
