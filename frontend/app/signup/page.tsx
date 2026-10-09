"use client";

import { Suspense } from "react";
import { AuthForm } from "@/components/auth-form";

export default function SignupPage() {
  return (
    <Suspense fallback={<p className="p-8 text-sm text-muted-foreground">Loading authentication…</p>}>
      <AuthForm mode="signup" />
    </Suspense>
  );
}
