"use client";

import { useEffect, useRef, useState } from "react";
import type { StreamEvent } from "@/types";
import { api } from "@/lib/api";
import { notify } from "@/lib/notify";

export function computeStreamReconnectDelayMs(attempt: number, randomValue = Math.random()): number {
  const exp = Math.min(15000, 1000 * Math.pow(2, Math.max(0, attempt)));
  const jitter = Math.floor(Math.max(0, Math.min(1, randomValue)) * 400);
  return exp + jitter;
}

export function useWorkflowStream(
  runId: string | null,
  options?: { active?: boolean; onReconnect?: () => void },
) {
  const [events, setEvents] = useState<StreamEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [reconnects, setReconnects] = useState(0);
  const seen = useRef(new Set<string>());
  const lastRunId = useRef<string | null>(null);
  const active = options?.active !== false;
  const activeRef = useRef(active);
  activeRef.current = active;
  const onReconnectRef = useRef(options?.onReconnect);
  onReconnectRef.current = options?.onReconnect;

  useEffect(() => {
    if (lastRunId.current !== runId) {
      lastRunId.current = runId;
      seen.current.clear();
      setEvents([]);
      setReconnects(0);
    }
    if (!runId || !active) {
      setConnected(false);
      return;
    }
    let source: EventSource | null = null;
    let retryTimer = 0;
    let closed = false;
    let attempt = 0;
    let hadDisconnect = false;

    const markLive = () => {
      if (closed) return;
      setConnected(true);
      attempt = 0;
      if (hadDisconnect) {
        hadDisconnect = false;
        onReconnectRef.current?.();
      }
    };

    const open = () => {
      if (closed || !activeRef.current) return;
      source?.close();
      source = new EventSource(api.workflow.streamUrl(runId), { withCredentials: true });
      source.addEventListener("ready", () => {
        markLive();
      });
      source.addEventListener("ping", () => {
        markLive();
      });
      source.addEventListener("workflow", (msg) => {
        markLive();
        const data = JSON.parse((msg as MessageEvent).data) as StreamEvent;
        const key = `${data.event}-${data.timestamp}-${data.agent}`;
        if (seen.current.has(key)) return;
        seen.current.add(key);
        setEvents((prev) => [...prev, data].slice(-200));
        if (data.event) notify(data.event);
      });
      source.onopen = () => {
        markLive();
      };
      source.onerror = () => {
        setConnected(false);
        source?.close();
        source = null;
        if (closed || !activeRef.current) return;
        hadDisconnect = true;
        const delay = computeStreamReconnectDelayMs(attempt);
        attempt += 1;
        setReconnects((count) => count + 1);
        window.clearTimeout(retryTimer);
        retryTimer = window.setTimeout(open, delay);
      };
    };
    open();
    return () => {
      closed = true;
      window.clearTimeout(retryTimer);
      source?.close();
      setConnected(false);
    };
  }, [runId, active]);

  return { events, connected, reconnects };
}
