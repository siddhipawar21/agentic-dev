import { classifyApiFailure } from "./api-error";

function assert(condition: unknown, message: string) {
  if (!condition) throw new Error(message);
}

const network = classifyApiFailure(undefined, "", true);
assert(network.kind === "network", "missing response is a network or CORS failure");
assert(network.message.includes("NEXT_PUBLIC_API_URL"), "network failure names the API setting");

const auth = classifyApiFailure(401, "Authentication required");
assert(auth.kind === "authentication", "401 is authentication");

const denied = classifyApiFailure(403, "Forbidden");
assert(denied.kind === "authorization", "403 is authorization");

const invalid = classifyApiFailure(422, "Project name cannot contain path characters.");
assert(invalid.kind === "validation", "422 is validation");

const provider = classifyApiFailure(502, "The model provider returned HTTP 502.");
assert(provider.kind === "provider", "provider failures stay distinct from generic server errors");

const server = classifyApiFailure(500, "An internal error occurred.");
assert(server.kind === "server", "500 is an internal server error");
assert(!server.message.includes("sk-"), "diagnostics do not invent credentials");

console.log("api-error tests passed");
