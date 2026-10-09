import type { Metadata } from "next";
import { NotFoundView } from "@/components/not-found-view";

export const metadata: Metadata = {
  title: "Page Not Found",
  description: "This address is not a page in Aegis Forge.",
  robots: { index: false, follow: false },
};

export default function NotFound() {
  return <NotFoundView />;
}
