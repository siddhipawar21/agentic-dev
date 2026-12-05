import assert from "node:assert/strict";
import nextConfig from "../next.config";
import { resolveProviderStatus } from "./provider-status";

async function run() {
  // 1. Verify next.config.ts rewrites both /health and /api/:path*
  assert.equal(typeof nextConfig.rewrites, "function", "nextConfig.rewrites must be defined");
  const rules = (await nextConfig.rewrites!()) as Array<{ source: string; destination: string }>;
  const healthRule = rules.find((r) => r.source === "/health");
  const apiRule = rules.find((r) => r.source === "/api/:path*");
  assert.ok(healthRule, "nextConfig.rewrites must proxy /health");
  assert.match(healthRule.destination, /\/health$/, "/health rewrite must point to backend /health");
  assert.ok(apiRule, "nextConfig.rewrites must proxy /api/:path*");

  // 2. Healthy /health response reports configured and allows starting a run
  const fromHealth = resolveProviderStatus({
    status: "ok",
    llm_configured: true,
    provider_ready: true,
    llm_provider: "openrouter",
    llm_model: "openrouter/free",
    configured_provider: "openrouter",
    configured_model: "openrouter/free",
    llm_message: "openrouter configured",
  });
  assert.equal(fromHealth.configured, true);
  assert.equal(fromHealth.statusKnown, true);
  assert.equal(fromHealth.canStart, true);
  assert.equal(fromHealth.badgeLabel, "Configured");
  assert.equal(fromHealth.provider, "openrouter");
  assert.equal(fromHealth.model, "openrouter/free");
  assert.equal(fromHealth.note, "openrouter · openrouter/free");
  assert.equal(fromHealth.startBlockedReason, "");

  // 3. Fallback to /api/integrations when /health is null
  const fromIntegrations = resolveProviderStatus(
    null,
    {
      llm: {
        provider: "openrouter",
        model: "openrouter/free",
        configured: true,
        message: "configured",
      },
    },
    new Error("Not Found"),
  );
  assert.equal(fromIntegrations.configured, true);
  assert.equal(fromIntegrations.statusKnown, true);
  assert.equal(fromIntegrations.canStart, true);
  assert.equal(fromIntegrations.badgeLabel, "Configured");
  assert.equal(fromIntegrations.provider, "openrouter");
  assert.equal(fromIntegrations.model, "openrouter/free");
  assert.equal(fromIntegrations.note, "openrouter · openrouter/free");

  // 4. Genuine missing API key on server stays Not configured and blocks starting a run
  const unconfigured = resolveProviderStatus({
    status: "ok",
    llm_configured: false,
    provider_ready: false,
    llm_provider: "openrouter",
    llm_model: "openrouter/free",
    configured_provider: "openrouter",
    configured_model: "openrouter/free",
    llm_message: "LLM provider not configured",
  });
  assert.equal(unconfigured.configured, false);
  assert.equal(unconfigured.statusKnown, true);
  assert.equal(unconfigured.canStart, false);
  assert.equal(unconfigured.badgeLabel, "Not configured");
  assert.match(unconfigured.note, /openrouter has no API key/);
  assert.match(unconfigured.startBlockedReason, /^Cannot start\./);

  // 5. Routing 404 or unreachable health endpoint is reported accurately, not as an invalid key
  const route404 = resolveProviderStatus(null, null, { status: 404, message: "Not Found" });
  assert.equal(route404.configured, false);
  assert.equal(route404.statusKnown, false);
  assert.equal(route404.canStart, false);
  assert.match(route404.note, /\/health.*404/);
  assert.doesNotMatch(route404.note, /no API key/);

  console.log("provider-status tests passed");
}

void run();
