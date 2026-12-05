import type { Health } from "@/types";

export type ProviderStatusView = {
  provider: string;
  model: string;
  configured: boolean;
  statusKnown: boolean;
  canStart: boolean;
  badgeLabel: "Configured" | "Not configured" | "Status unavailable";
  message: string;
  note: string;
  startBlockedReason: string;
};

type LlmIntegration = {
  provider?: unknown;
  model?: unknown;
  configured?: unknown;
  message?: unknown;
};

export function resolveProviderStatus(
  health?: Partial<Health> | Record<string, unknown> | null,
  integrations?: Record<string, unknown> | null,
  healthError?: unknown,
): ProviderStatusView {
  const h = (health || null) as Record<string, unknown> | null;
  const llm = ((integrations?.llm as LlmIntegration | undefined) || null) as LlmIntegration | null;

  const hasHealthStatus =
    h !== null &&
    (typeof h.provider_ready === "boolean" || typeof h.llm_configured === "boolean");
  const hasIntegStatus = llm !== null && typeof llm.configured === "boolean";

  const statusKnown = hasHealthStatus || hasIntegStatus;
  const configured = hasHealthStatus
    ? Boolean(h?.provider_ready ?? h?.llm_configured)
    : hasIntegStatus
      ? Boolean(llm?.configured)
      : false;

  const providerRaw =
    h?.configured_provider ||
    h?.llm_provider ||
    llm?.provider ||
    (statusKnown ? "unconfigured" : "Not recorded");
  const modelRaw =
    h?.configured_model ||
    h?.llm_model ||
    llm?.model ||
    "Not recorded";

  const provider = String(providerRaw);
  const model = String(modelRaw);

  if (statusKnown) {
    const note = configured
      ? `${provider} · ${model}`
      : `${provider} has no API key. Add it on the server before starting a run.`;
    const rawMessage = h?.llm_message || llm?.message;
    const message = rawMessage
      ? String(rawMessage)
      : configured
        ? `${provider} configured`
        : "LLM provider not configured";
    return {
      provider,
      model,
      configured,
      statusKnown: true,
      canStart: configured,
      badgeLabel: configured ? "Configured" : "Not configured",
      message,
      note,
      startBlockedReason: configured ? "" : `Cannot start. ${note}`,
    };
  }

  const errStatus =
    typeof healthError === "object" && healthError !== null && "status" in healthError
      ? (healthError as { status?: unknown }).status
      : undefined;
  const errMessage =
    healthError instanceof Error && healthError.message.trim()
      ? healthError.message.trim()
      : typeof healthError === "string" && healthError.trim()
        ? healthError.trim()
        : "";

  let note = "Provider status unavailable (could not reach backend health check).";
  if (errStatus === 404) {
    note = "Health check endpoint (/health) returned 404 (frontend route not proxied to backend).";
  } else if (errMessage) {
    note = `Provider status check failed: ${errMessage}`;
  }

  return {
    provider,
    model,
    configured: false,
    statusKnown: false,
    canStart: false,
    badgeLabel: "Status unavailable",
    message: note,
    note,
    startBlockedReason: `Cannot start. ${note}`,
  };
}
