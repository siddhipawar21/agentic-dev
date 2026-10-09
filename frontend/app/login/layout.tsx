import type { Metadata } from "next";
import { publicMeta } from "@/lib/metadata";

export const metadata: Metadata = publicMeta(
  "Sign In",
  "Sign in to Aegis Forge with email and password, or Google OAuth when it is configured.",
);

export default function LoginLayout({ children }: { children: React.ReactNode }) {
  return children;
}
