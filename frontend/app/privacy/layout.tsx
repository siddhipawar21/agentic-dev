import type { Metadata } from "next";
import { publicMeta } from "@/lib/metadata";

export const metadata: Metadata = publicMeta(
  "Privacy Policy",
  "Draft privacy description of how Aegis Forge handles accounts, sessions, and project data. Confirm details with the operator before launch.",
);

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
