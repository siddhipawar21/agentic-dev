"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useActiveRun } from "@/components/active-run-provider";

export default function CommandCenterRedirect() {
  const router = useRouter();
  const { run, loading } = useActiveRun();

  useEffect(() => {
    if (loading) return;
    router.replace(run ? `/runs/${run.id}` : "/projects/new");
  }, [loading, run, router]);

  return <p className="text-sm text-muted-foreground">Opening command center…</p>;
}
