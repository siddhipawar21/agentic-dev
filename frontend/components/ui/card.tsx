import { cn } from "@/lib/utils";

export function Card({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("surface p-5", className)} {...props} />;
}

export function Badge({
  children,
  tone = "neutral",
}: {
  children: React.ReactNode;
  tone?: "neutral" | "ok" | "warn" | "bad" | "demo";
}) {
  const map = {
    neutral: "bg-muted text-muted-foreground",
    ok: "bg-emerald-600/10 text-emerald-800 dark:text-emerald-300",
    warn: "bg-amber-600/10 text-amber-900 dark:text-amber-200",
    bad: "bg-red-600/10 text-red-800 dark:text-red-300",
    demo: "border border-border bg-background text-muted-foreground",
  };
  return (
    <span className={cn("inline-flex items-center rounded-md px-2 py-0.5 text-[11px] font-medium tracking-wide", map[tone])}>
      {children}
    </span>
  );
}
