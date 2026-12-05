export type ApiFailureKind =
  | "network"
  | "authentication"
  | "authorization"
  | "validation"
  | "provider"
  | "server"
  | "unknown";

export function classifyApiFailure(status: number | undefined, detail: string, network = false): { kind: ApiFailureKind; message: string } {
  const text = detail.trim() || "Request failed";
  if (network || status == null) {
    return {
      kind: "network",
      message:
        "The browser could not reach the API. This is a network failure or a CORS failure. Confirm NEXT_PUBLIC_API_URL matches the single running backend.",
    };
  }
  if (status === 401) {
    return { kind: "authentication", message: text || "Authentication required. Sign in again." };
  }
  if (status === 403) {
    return { kind: "authorization", message: text || "You do not have access to this resource." };
  }
  if (status === 400 || status === 422) {
    return { kind: "validation", message: text };
  }
  if (status === 429 || /provider|openrouter|openai|gemini|model/i.test(text)) {
    return { kind: "provider", message: text };
  }
  if (status >= 500) {
    return { kind: "server", message: text || "The server could not complete the request." };
  }
  return { kind: "unknown", message: text };
}
