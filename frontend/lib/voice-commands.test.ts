import { routeFromTranscript } from "./voice-commands";

function assert(cond: unknown, msg: string) {
  if (!cond) throw new Error(msg);
}

assert(routeFromTranscript("Start a project") === "/projects/new", "start project");
assert(routeFromTranscript("open the preview") === "/runs", "preview");
assert(routeFromTranscript("show me the current workflow") === "/runs", "workflow");
assert(routeFromTranscript("search memory") === "/memory", "memory");
assert(routeFromTranscript("hello") === null, "unknown");
console.log("voice-commands tests passed");
