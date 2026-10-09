import type { Metadata } from "next";
import { workspaceMeta } from "@/lib/metadata";

export const metadata: Metadata = workspaceMeta("Command Center");

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
