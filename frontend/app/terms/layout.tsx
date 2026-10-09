import type { Metadata } from "next";
import { publicMeta } from "@/lib/metadata";

export const metadata: Metadata = publicMeta(
  "Terms & Conditions",
  "Draft terms for using Aegis Forge. This document requires legal review before a public commercial launch.",
);

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
