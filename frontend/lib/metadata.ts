import type { Metadata } from "next";

export function workspaceMeta(title: string): Metadata {
  return {
    title,
    description: "Aegis Forge workspace for planning, coding, testing, review, and evaluation.",
    robots: { index: false, follow: false },
  };
}

export function publicMeta(title: string, description: string): Metadata {
  return {
    title,
    description,
    openGraph: {
      title: `${title} | Aegis Forge`,
      description,
      siteName: "Aegis Forge",
      type: "website",
    },
    robots: { index: true, follow: true },
  };
}
