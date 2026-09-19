export function routeFromTranscript(text: string): string | null {
  const t = text.toLowerCase();
  if (t.includes("new project") || t.includes("start a project") || t.includes("start a new")) return "/projects/new";
  if (t.includes("preview") || t.includes("open the preview")) return "/runs";
  if (t.includes("workflow") || t.includes("current run") || t.includes("show my current")) return "/runs";
  if (t.includes("memory") || t.includes("search project memory")) return "/memory";
  if (t.includes("evaluation")) return "/evaluations";
  if (t.includes("planner") || t.includes("agents")) return "/agents";
  if (t.includes("settings")) return "/settings";
  if (t.includes("dashboard")) return "/dashboard";
  return null;
}
