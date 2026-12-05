import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

// Browser calls stay on this site. next.config.ts proxies /api to the local backend
// (API_PROXY_TARGET or NEXT_PUBLIC_API_URL, default http://127.0.0.1:18765).
// A cross-origin call to 127.0.0.1 from localhost is blocked by the browser as "Failed to fetch".
export const API_URL = "";
