"use client";

import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { writeDemoAuth } from "@/lib/demo-auth";

export default function LoginPage() {
  const router = useRouter();

  function enter(method: "google" | "email") {
    writeDemoAuth(method);
    router.replace("/dashboard");
  }

  return (
    <div className="mx-auto flex min-h-[70vh] max-w-sm flex-col items-center justify-center px-4 text-center">
      <p className="font-serif text-3xl tracking-tight">Aegis Forge</p>
      <p className="mt-2 text-[11px] uppercase tracking-[0.18em] text-muted-foreground">
        AI software engineering command center
      </p>
      <div className="mt-8 w-full space-y-2">
        <Button className="w-full" onClick={() => enter("google")}>
          Continue with Google
        </Button>
        <Button className="w-full" variant="outline" onClick={() => enter("email")}>
          Continue with Email
        </Button>
      </div>
      <p className="mt-6 text-xs text-muted-foreground">Demo authentication. Continue with Google and Continue with Email both create a local demo session. No Google OAuth or API keys are configured.</p>
    </div>
  );
}
