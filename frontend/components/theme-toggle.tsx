"use client";

import { useEffect, useState } from "react";
import { useTheme } from "next-themes";
import { Monitor, Moon, Sun } from "lucide-react";
import { Button } from "@/components/ui/button";

export function ThemeToggle() {
  const { theme, setTheme, resolvedTheme } = useTheme();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const cycle = () => {
    if (theme === "dark") setTheme("light");
    else if (theme === "light") setTheme("system");
    else setTheme("dark");
  };

  return (
    <Button
      variant="outline"
      size="icon"
      aria-label="Cycle color theme"
      onClick={cycle}
      title={mounted ? `Theme: ${theme || "system"}` : "Theme"}
    >
      {!mounted || resolvedTheme !== "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
      <span className="sr-only">Light, dark, and system themes</span>
      <Monitor className="sr-only" />
    </Button>
  );
}

export function ThemeSelector() {
  const { theme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  const current = mounted ? theme || "system" : "system";
  return (
    <div className="flex flex-wrap gap-2">
      {(["light", "dark", "system"] as const).map((value) => (
        <Button key={value} variant={current === value ? "default" : "outline"} size="sm" onClick={() => setTheme(value)}>
          {value === "light" ? "Light" : value === "dark" ? "Dark" : "System"}
        </Button>
      ))}
    </div>
  );
}
