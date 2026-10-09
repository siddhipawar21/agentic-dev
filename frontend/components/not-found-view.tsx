"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { fetchCurrentUser } from "@/lib/auth";
import { SiteCopyright } from "@/components/site-copyright";

export function NotFoundView() {
  const router = useRouter();
  const [authed, setAuthed] = useState<boolean | null>(null);

  useEffect(() => {
    fetchCurrentUser()
      .then((user) => setAuthed(Boolean(user)))
      .catch(() => setAuthed(false));
  }, []);

  return (
    <div className="mx-auto flex min-h-[70vh] max-w-md flex-col items-center justify-center px-4 text-center">
      <Link href={authed ? "/" : "/login"} className="font-serif text-3xl tracking-tight" aria-label="Aegis Forge home">
        Aegis Forge
      </Link>
      <h1 className="mt-4 text-xl font-semibold">Page not found</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        That address is not a page in this workspace. Check the URL or return to a known route.
      </p>
      <div className="mt-6 flex flex-wrap justify-center gap-2">
        <Button type="button" variant="outline" onClick={() => router.back()}>
          Back
        </Button>
        {authed ? (
          <Button asChild>
            <Link href="/dashboard">Go to Dashboard</Link>
          </Button>
        ) : (
          <Button asChild>
            <Link href="/login">Go to Login</Link>
          </Button>
        )}
      </div>
      <SiteCopyright className="mt-10 text-xs text-muted-foreground" />
    </div>
  );
}
