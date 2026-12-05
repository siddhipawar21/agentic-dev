"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { api } from "@/lib/api";
import type { Project } from "@/types";
import { Button } from "@/components/ui/button";

const FILTERS = ["all", "in_progress", "completed", "failed", "cancelled", "interrupted", "archived"] as const;
type Filter = (typeof FILTERS)[number];

const FILTER_LABEL: Record<Filter, string> = {
  all: "All",
  in_progress: "In progress",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
  interrupted: "Interrupted",
  archived: "Archived",
};

function matchesFilter(project: Project, filter: Filter) {
  if (filter === "archived") return Boolean(project.archived_at);
  if (project.archived_at) return false;
  const status = project.latest_run_status || "";
  if (filter === "all") return true;
  if (filter === "in_progress") return ["queued", "running", "awaiting_plan_approval"].includes(status);
  return status === filter;
}

export default function ProjectsPage() {
  const router = useRouter();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [sort, setSort] = useState<"updated" | "created" | "name">("updated");
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);

  function load() {
    setError(null);
    api.projects
      .list()
      .then(setProjects)
      .catch((e) => setError(e instanceof Error ? e.message : "Projects could not be loaded."));
  }

  useEffect(() => {
    load();
  }, []);

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const rows = (projects || []).filter((project) => {
      if (!matchesFilter(project, filter)) return false;
      if (!needle) return true;
      return [project.name, project.description, project.requirements, project.technology_preferences]
        .join(" ")
        .toLowerCase()
        .includes(needle);
    });
    rows.sort((a, b) => {
      const pin = Number(Boolean(b.pinned)) - Number(Boolean(a.pinned));
      if (pin) return pin;
      if (sort === "name") return a.name.localeCompare(b.name);
      const left = Date.parse(sort === "updated" ? a.updated_at || a.created_at : a.created_at);
      const right = Date.parse(sort === "updated" ? b.updated_at || b.created_at : b.created_at);
      return right - left;
    });
    return rows;
  }, [projects, query, filter, sort]);

  const pageSize = 8;
  const pageCount = Math.max(1, Math.ceil(visible.length / pageSize));
  const currentPage = Math.min(page, pageCount - 1);
  const slice = visible.slice(currentPage * pageSize, currentPage * pageSize + pageSize);
  const recent = (projects || []).filter((project) => !project.archived_at).slice(0, 3);

  async function act(id: string, action: "archive" | "restore" | "duplicate" | "pin") {
    setBusy(`${action}:${id}`);
    try {
      if (action === "archive") await api.projects.archive(id);
      if (action === "restore") await api.projects.restore(id);
      if (action === "duplicate") {
        const copy = await api.projects.duplicate(id);
        toast.success("Project duplicated. History and memory were not copied.");
        router.push(`/projects/${copy.id}`);
        return;
      }
      if (action === "pin") {
        const project = projects?.find((item) => item.id === id);
        await api.projects.update(id, { pinned: !project?.pinned });
      }
      if (action === "archive") toast.success("Project archived.");
      if (action === "restore") toast.success("Project restored.");
      load();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "That project action failed.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-[11px] uppercase tracking-[0.18em] text-muted-foreground">Workspace</p>
          <h1 className="mt-1 font-serif text-3xl tracking-tight">Project history</h1>
          <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
            Open an existing project, add requirements, and continue from the files that are already saved.
          </p>
        </div>
        <Button asChild>
          <Link href="/projects/new">Start new project</Link>
        </Button>
      </div>

      {error && (
        <div className="rounded-lg border border-destructive/40 bg-card p-4 text-sm" role="alert">
          <p className="font-medium text-destructive">Projects could not be loaded.</p>
          <p className="mt-1 text-muted-foreground">{error}</p>
          <Button className="mt-3" size="sm" variant="outline" onClick={load}>
            Retry
          </Button>
        </div>
      )}

      {projects === null && !error && <p className="text-sm text-muted-foreground">Loading projects…</p>}

      {projects && projects.length === 0 && !error && (
        <div className="rounded-lg border border-border bg-card px-5 py-16">
          <p className="font-serif text-2xl">Your software projects will appear here.</p>
          <p className="mt-2 text-sm text-muted-foreground">No projects yet. Start one when you are ready to plan an application.</p>
        </div>
      )}

      {projects && projects.length > 0 && (
        <>
          <section>
            <h2 className="text-sm font-medium">Recent projects</h2>
            <ul className="mt-3 grid gap-3 md:grid-cols-3">
              {recent.map((project) => (
                <li key={project.id} className="rounded-lg border border-border bg-card p-4">
                  <p className="font-medium">{project.name}</p>
                  <p className="mt-1 line-clamp-2 text-xs text-muted-foreground">{project.description || project.requirements || "No description"}</p>
                  <Link className="mt-3 inline-block text-sm underline-offset-4 hover:underline" href={`/projects/${project.id}`}>
                    Continue project
                  </Link>
                </li>
              ))}
            </ul>
          </section>

          <div className="flex flex-wrap items-center gap-2">
            <label className="sr-only" htmlFor="project-search">
              Search projects
            </label>
            <input
              id="project-search"
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setPage(0);
              }}
              placeholder="Search name, description, or stack"
              className="h-10 min-w-[16rem] flex-1 rounded-lg border border-border bg-card px-3 text-sm"
            />
            <label className="sr-only" htmlFor="project-sort">
              Sort projects
            </label>
            <select
              id="project-sort"
              value={sort}
              onChange={(event) => setSort(event.target.value as typeof sort)}
              className="h-10 rounded-lg border border-border bg-card px-3 text-sm"
            >
              <option value="updated">Last updated</option>
              <option value="created">Created</option>
              <option value="name">Name</option>
            </select>
          </div>
          <div className="flex flex-wrap gap-2" role="tablist" aria-label="Project status">
            {FILTERS.map((item) => (
              <button
                key={item}
                type="button"
                role="tab"
                aria-selected={filter === item}
                className={`rounded-md border px-3 py-1 text-xs ${filter === item ? "border-primary bg-primary text-primary-foreground" : "border-border bg-card"}`}
                onClick={() => {
                  setFilter(item);
                  setPage(0);
                }}
              >
                {FILTER_LABEL[item]}
              </button>
            ))}
          </div>

          {visible.length === 0 && <p className="text-sm text-muted-foreground">No projects match this search or filter.</p>}

          <ul className="divide-y divide-border/70">
            {slice.map((project) => (
              <li key={project.id} className="py-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h2 className="font-serif text-xl">
                      {project.pinned ? "Pinned · " : ""}
                      {project.name}
                    </h2>
                    <p className="mt-1 text-sm text-muted-foreground">{project.description || project.requirements || "No description"}</p>
                    <p className="mt-2 text-xs text-muted-foreground">
                      {project.technology_preferences || "Stack not recorded"} · Created {new Date(project.created_at).toLocaleString()} · Updated{" "}
                      {project.updated_at ? new Date(project.updated_at).toLocaleString() : "Not recorded"} · {project.file_count ?? 0} files ·{" "}
                      {project.latest_run_status ? `${project.latest_run_status} (${project.latest_run_phase || "phase not recorded"})` : "No runs yet"}
                    </p>
                  </div>
                  <Button asChild size="sm">
                    <Link href={`/projects/${project.id}`}>Continue project</Link>
                  </Button>
                </div>
                <div className="mt-3 flex flex-wrap gap-3 text-sm">
                  <Link className="underline-offset-4 hover:underline" href={`/files/${project.id}`}>
                    Files
                  </Link>
                  {project.latest_run_id && (
                    <Link className="underline-offset-4 hover:underline" href={`/runs/${project.latest_run_id}`}>
                      View run
                    </Link>
                  )}
                  <button type="button" className="underline-offset-4 hover:underline" disabled={busy === `pin:${project.id}`} onClick={() => act(project.id, "pin")}>
                    {project.pinned ? "Unpin" : "Pin"}
                  </button>
                  <button type="button" className="underline-offset-4 hover:underline" disabled={busy === `duplicate:${project.id}`} onClick={() => act(project.id, "duplicate")}>
                    Duplicate
                  </button>
                  {project.archived_at ? (
                    <button type="button" className="underline-offset-4 hover:underline" disabled={busy === `restore:${project.id}`} onClick={() => act(project.id, "restore")}>
                      Restore
                    </button>
                  ) : (
                    <button type="button" className="underline-offset-4 hover:underline" disabled={busy === `archive:${project.id}`} onClick={() => act(project.id, "archive")}>
                      Archive
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
          {pageCount > 1 && (
            <div className="flex items-center gap-3 text-sm">
              <Button type="button" size="sm" variant="outline" disabled={currentPage === 0} onClick={() => setPage((value) => Math.max(0, value - 1))}>
                Previous
              </Button>
              <span>
                Page {currentPage + 1} of {pageCount}
              </span>
              <Button type="button" size="sm" variant="outline" disabled={currentPage >= pageCount - 1} onClick={() => setPage((value) => value + 1)}>
                Next
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
