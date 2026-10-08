export const DEMO_AUTH_KEY = "aegis-demo-auth";

export type DemoAuth = {
  method: "google" | "email";
  at: string;
};

export function readDemoAuth(): DemoAuth | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(DEMO_AUTH_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as DemoAuth;
    if (parsed?.method && parsed?.at) return parsed;
    return null;
  } catch {
    return null;
  }
}

export function writeDemoAuth(method: DemoAuth["method"]): DemoAuth {
  const session: DemoAuth = { method, at: new Date().toISOString() };
  window.localStorage.setItem(DEMO_AUTH_KEY, JSON.stringify(session));
  window.dispatchEvent(new Event("aegis-demo-auth"));
  return session;
}

export function clearDemoAuth() {
  window.localStorage.removeItem(DEMO_AUTH_KEY);
  window.dispatchEvent(new Event("aegis-demo-auth"));
}

export function isPublicPath(path: string) {
  return path === "/" || path === "/login";
}
