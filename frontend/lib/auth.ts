import { API_URL } from "./utils";

export type AuthUser = {
  id: string;
  email: string;
  name: string;
  picture?: string;
  provider: string;
};

export type AuthConfig = {
  google_configured: boolean;
  password_auth?: boolean;
  auth_required: boolean;
  frontend_url: string;
  redirect_uri: string;
  missing: string[];
  session_ttl_hours: number;
  demo_credentials?: { email: string; password: string; name?: string; label?: string } | null;
};

const PUBLIC_EXACT = new Set(["/", "/login", "/signup", "/terms", "/privacy"]);
const PROTECTED_PREFIXES = [
  "/dashboard",
  "/projects",
  "/agents",
  "/memory",
  "/evaluations",
  "/runs",
  "/docs",
  "/settings",
  "/command-center",
  "/files",
];

export function isPublicPath(path: string) {
  if (PUBLIC_EXACT.has(path)) return true;
  return path.startsWith("/terms/") || path.startsWith("/privacy/");
}

export function isProtectedPath(path: string) {
  return PROTECTED_PREFIXES.some((prefix) => path === prefix || path.startsWith(`${prefix}/`));
}

export function safeNextPath(value: string | null | undefined, fallback = "/dashboard") {
  const path = (value || "").trim();
  if (!path.startsWith("/") || path.startsWith("//") || path.includes("://") || path.includes("\\")) {
    return fallback;
  }
  if (path.startsWith("/login") || path.startsWith("/signup")) return fallback;
  return path;
}

export function loginUrl(next?: string | null) {
  const dest = safeNextPath(next, "/dashboard");
  return `/login?next=${encodeURIComponent(dest)}`;
}

export async function fetchAuthConfig(): Promise<AuthConfig> {
  try {
    const res = await fetch(`${API_URL}/api/auth/config`, { cache: "no-store", credentials: "include" });
    if (!res.ok) {
      return {
        google_configured: false,
        auth_required: true,
        frontend_url: "",
        redirect_uri: "",
        missing: ["AUTH_SERVICE"],
        session_ttl_hours: 168,
      };
    }
    return res.json();
  } catch {
    return {
      google_configured: false,
      auth_required: true,
      frontend_url: "",
      redirect_uri: "",
      missing: ["AUTH_SERVICE"],
      session_ttl_hours: 168,
    };
  }
}

export async function fetchCurrentUser(): Promise<AuthUser | null> {
  try {
    const res = await fetch(`${API_URL}/api/auth/me`, { cache: "no-store", credentials: "include" });
    if (res.status === 401) return null;
    if (!res.ok) return null;
    return res.json();
  } catch {
    return null;
  }
}

export function googleStartUrl(next?: string | null) {
  const dest = safeNextPath(next, "/dashboard");
  return `${API_URL}/api/auth/google/start?next=${encodeURIComponent(dest)}`;
}

export async function logoutSession() {
  await fetch(`${API_URL}/api/auth/logout`, { method: "POST", credentials: "include" });
}

export async function passwordLogin(email: string, password: string): Promise<AuthUser> {
  const res = await fetch(`${API_URL}/api/auth/login`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : "Login failed");
  }
  return res.json();
}

export async function passwordSignup(email: string, password: string, name: string): Promise<AuthUser> {
  const res = await fetch(`${API_URL}/api/auth/signup`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password, name }),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : "Signup failed");
  }
  return res.json();
}
