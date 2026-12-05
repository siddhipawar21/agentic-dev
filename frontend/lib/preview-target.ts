export type PreviewRuntime = {
  state?: string;
  preview_target?: string;
  has_frontend?: boolean;
  open_path?: string;
  frontend_status?: string;
};

export function showsFrontendFirst(runtime: PreviewRuntime): boolean {
  if (runtime.preview_target === "api") return false;
  if (runtime.preview_target === "frontend") return true;
  return runtime.open_path === "/" || Boolean(runtime.has_frontend);
}

export function initialPreviewTab(runtime: PreviewRuntime): "preview" | "api" | null {
  if (runtime.state !== "RUNNING" && runtime.state !== "FAILED") return null;
  return showsFrontendFirst(runtime) ? "preview" : "api";
}

export function previewBadge(runtime: PreviewRuntime, allowed: boolean): string {
  if (!allowed) return "UNAVAILABLE";
  if (runtime.has_frontend && runtime.frontend_status === "failed") return "FAILED";
  return runtime.state || "IDLE";
}
