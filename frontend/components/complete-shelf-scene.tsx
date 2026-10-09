"use client";

import { useEffect, useRef } from "react";
import { CompleteShelfLandingPage } from "@designcodeio/threeui/components/CompleteShelfLandingPage";
import { useTheme } from "next-themes";

export function CompleteShelfScene({
  volumeIndex = 0,
  variant = "wallpaper",
  onVolumeSelect,
  closeNonce = 0,
}: {
  volumeIndex?: number;
  variant?: "wallpaper" | "stage";
  onVolumeSelect?: (index: number) => void;
  closeNonce?: number;
}) {
  const { resolvedTheme } = useTheme();
  const frameRef = useRef<HTMLDivElement>(null);
  const lastIndex = useRef<number | null>(null);
  const selectRef = useRef(onVolumeSelect);
  selectRef.current = onVolumeSelect;

  useEffect(() => {
    const root = frameRef.current;
    if (!root) return;
    const host = root;

    function iframe(): HTMLIFrameElement | null {
      return host.querySelector("iframe");
    }

    function post(payload: Record<string, unknown>) {
      const frame = iframe();
      if (!frame?.contentWindow) return;
      frame.contentWindow.postMessage(payload, "*");
    }

    function onMessage(event: MessageEvent) {
      const data = event.data;
      if (!data || typeof data !== "object") return;
      if (data.type === "aegis-shelf-ready") {
        post({ type: "aegis-theme", mode: resolvedTheme === "light" ? "light" : "dark" });
        if (variant === "wallpaper") {
          post({ type: "aegis-select", index: volumeIndex, announce: false });
          lastIndex.current = volumeIndex;
        }
      }
      if (data.type === "aegis-volume" && typeof data.index === "number") {
        lastIndex.current = data.index;
        selectRef.current?.(data.index);
      }
      if (data.type === "aegis-escape") {
        selectRef.current?.(-1);
      }
    }

    window.addEventListener("message", onMessage);
    const frame = iframe();
    const onLoad = () => {
      post({ type: "aegis-theme", mode: resolvedTheme === "light" ? "light" : "dark" });
    };
    frame?.addEventListener("load", onLoad);
    return () => {
      window.removeEventListener("message", onMessage);
      frame?.removeEventListener("load", onLoad);
    };
  }, [resolvedTheme, volumeIndex, variant]);

  useEffect(() => {
    const frame = frameRef.current?.querySelector("iframe");
    if (!frame?.contentWindow) return;
    frame.contentWindow.postMessage(
      { type: "aegis-theme", mode: resolvedTheme === "light" ? "light" : "dark" },
      "*",
    );
  }, [resolvedTheme]);

  useEffect(() => {
    if (!closeNonce) return;
    const frame = frameRef.current?.querySelector("iframe");
    frame?.contentWindow?.postMessage({ type: "aegis-close" }, "*");
  }, [closeNonce]);

  useEffect(() => {
    if (variant !== "wallpaper") return;
    if (lastIndex.current === volumeIndex) return;
    const frame = frameRef.current?.querySelector("iframe");
    if (!frame?.contentWindow) return;
    lastIndex.current = volumeIndex;
    frame.contentWindow.postMessage({ type: "aegis-select", index: volumeIndex, announce: false }, "*");
  }, [volumeIndex, variant]);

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
