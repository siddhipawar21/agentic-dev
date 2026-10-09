"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { Highlight, themes } from "prism-react-renderer";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { toast } from "sonner";

export default function FilesPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const [files, setFiles] = useState<{ path: string; type: string; size: number }[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [content, setContent] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.projects
      .files(projectId)
      .then((r) => {
        const list = r.files.filter((f) => f.type === "file");
        setFiles(list);
        if (list[0]) setActive(list[0].path);
      })
      .catch((e) => {
        const msg = e instanceof Error ? e.message : "Could not load files";
        setError(
          msg.toLowerCase().includes("no generated files")
            ? "No generated files yet. Files appear after the plan is approved and the Coder writes the workspace."
            : msg,
        );
      });
  }, [projectId]);

  useEffect(() => {
    if (!active) return;
    api.projects.fileContent(projectId, active).then((r) => setContent(r.content)).catch((e) => setError(e.message));
  }, [active, projectId]);

  const lang = useMemo(() => {
    if (!active) return "text";
    if (active.endsWith(".py")) return "python";
    if (active.endsWith(".md")) return "markdown";
    if (active.endsWith(".json")) return "json";
    return "text";
  }, [active]);

  return (
    <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,280px)_minmax(0,1fr)]">
      <Card className="h-fit">
        <h1 className="text-sm font-semibold">generated_projects/{projectId.slice(0, 8)}</h1>
        <ul className="mt-3 space-y-1 font-mono text-xs">
          {files.length === 0 && <li className="text-muted-foreground">No files yet</li>}
          {files.map((f) => (
            <li key={f.path}>
              <button className={`w-full rounded px-2 py-1 text-left hover:bg-muted ${active === f.path ? "bg-muted" : ""}`} onClick={() => setActive(f.path)}>
                {f.path}
              </button>
            </li>
          ))}
        </ul>
        <div className="mt-4 flex gap-2">
          <Button size="sm" variant="outline" asChild>
            <a href={api.projects.downloadUrl(projectId)}>Download zip</a>
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(content);
                toast.success("Copied to clipboard");
              } catch {
                toast.error("Could not copy to clipboard");
              }
            }}
          >
            Copy
          </Button>
        </div>
      </Card>
      <Card>
        {error && <p className="text-sm text-muted-foreground">{error}</p>}
        <p className="mb-2 font-mono text-xs text-muted-foreground">{active || "Select a file"}</p>
        <Highlight theme={themes.nightOwl} code={content || "# empty"} language={lang}>
          {({ className, style, tokens, getLineProps, getTokenProps }) => (
            <pre className={`${className} max-h-[70vh] overflow-auto rounded-lg p-3 text-[12px]`} style={style}>
              {tokens.map((line, i) => (
                <div key={i} {...getLineProps({ line })}>
                  {line.map((token, key) => (
                    <span key={key} {...getTokenProps({ token })} />
                  ))}
                </div>
              ))}
            </pre>
          )}
        </Highlight>
      </Card>
    </div>
  );
}
