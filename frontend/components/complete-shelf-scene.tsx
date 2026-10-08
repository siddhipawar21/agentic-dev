"use client";

import { useEffect, useRef } from "react";
import { CompleteShelfLandingPage } from "@designcodeio/threeui/components/CompleteShelfLandingPage";
import { useTheme } from "next-themes";

export function CompleteShelfScene({
  volumeIndex,
  variant = "wallpaper",
}: {
  volumeIndex: number;
  variant?: "wallpaper" | "stage";
}) {
  const { resolvedTheme } = useTheme();
  const frameRef = useRef<HTMLDivElement>(null);
  const readyRef = useRef(false);
  const lastIndex = useRef<number | null>(null);

  useEffect(() => {
    const root = frameRef.current;
    if (!root) return;

    function iframe(): HTMLIFrameElement | null {
      return root?.querySelector("iframe") ?? null;
    }

    function post(payload: Record<string, unknown>) {
      const frame = iframe();
      if (!frame?.contentWindow) return;
      frame.contentWindow.postMessage(payload, "*");
    }

    function onMessage(event: MessageEvent) {
      if (event.data?.type === "aegis-shelf-ready") {
        readyRef.current = true;
        post({ type: "aegis-theme", mode: resolvedTheme === "light" ? "light" : "dark" });
        post({ type: "aegis-select", index: volumeIndex, announce: false });
        lastIndex.current = volumeIndex;
      }
    }

    window.addEventListener("message", onMessage);
    const frame = iframe();
    if (frame) {
      frame.addEventListener("load", () => {
        readyRef.current = true;
        post({ type: "aegis-theme", mode: resolvedTheme === "light" ? "light" : "dark" });
        post({ type: "aegis-select", index: volumeIndex, announce: false });
      });
    }
    return () => window.removeEventListener("message", onMessage);
  }, [resolvedTheme, volumeIndex]);

  useEffect(() => {
    const frame = frameRef.current?.querySelector("iframe");
    if (!frame?.contentWindow) return;
    frame.contentWindow.postMessage(
      { type: "aegis-theme", mode: resolvedTheme === "light" ? "light" : "dark" },
      "*",
    );
  }, [resolvedTheme]);

  useEffect(() => {
    if (lastIndex.current === volumeIndex) return;
    const frame = frameRef.current?.querySelector("iframe");
    if (!frame?.contentWindow) return;
    lastIndex.current = volumeIndex;
    frame.contentWindow.postMessage({ type: "aegis-select", index: volumeIndex, announce: false }, "*");
  }, [volumeIndex]);

  return (
    <div
      ref={frameRef}
      className={variant === "stage" ? "shader-frame shader-frame--stage" : "shader-frame"}
      data-theme={resolvedTheme || "dark"}
      aria-hidden="false"
    >
      <CompleteShelfLandingPage
        headingFont="iowan-old-style"
        bodyFont="inter"
        headingWeight="400"
        bodyWeight="400"
        primaryColor="#c87046"
        headingSize={60}
        bodySize={12}
        headingLetterSpacing={-0.055}
      />
    </div>
  );
}
