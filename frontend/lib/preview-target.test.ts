import assert from "node:assert/strict";
import { initialPreviewTab, previewBadge, showsFrontendFirst } from "./preview-target";

const backend = { state: "RUNNING", app_type: "fastapi", open_path: "/docs", preview_target: "api", has_frontend: false };
assert.equal(showsFrontendFirst(backend), false);
assert.equal(initialPreviewTab(backend), "api");
assert.equal(previewBadge(backend, true), "RUNNING");

const frontend = { state: "RUNNING", preview_target: "frontend", has_frontend: true, open_path: "/", frontend_status: "healthy" };
assert.equal(showsFrontendFirst(frontend), true);
assert.equal(initialPreviewTab(frontend), "preview");
assert.equal(previewBadge(frontend, true), "RUNNING");

const failedFrontend = { ...frontend, state: "RUNNING", frontend_status: "failed" };
assert.equal(previewBadge(failedFrontend, true), "FAILED");
assert.equal(initialPreviewTab({ state: "STARTING", preview_target: "frontend" }), null);
assert.equal(previewBadge(frontend, false), "UNAVAILABLE");
assert.equal(showsFrontendFirst({ open_path: "/" }), true);
assert.equal(initialPreviewTab({ state: "RUNNING", open_path: "/" }), "preview");
assert.equal(showsFrontendFirst({ open_path: "/docs" }), false);

console.log("preview-target tests passed");
