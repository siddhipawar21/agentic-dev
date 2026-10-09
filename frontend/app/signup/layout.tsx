import type { Metadata } from "next";
import { publicMeta } from "@/lib/metadata";

export const metadata: Metadata = publicMeta(
  "Sign Up",
  "Create an Aegis Forge account with email and password to access the software engineering workspace.",
);

export default function SignupLayout({ children }: { children: React.ReactNode }) {
  return children;
}
