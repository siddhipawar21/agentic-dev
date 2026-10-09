"use client";

import { useEffect, useRef, useState } from "react";
import type { StreamEvent } from "@/types";
import { api } from "@/lib/api";
import { notify } from "@/lib/notify";

export function useWorkflowStream(runId: string | null) {
  const [events, setEvents] = useState<StreamEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const seen = useRef(new Set<string>());

  useEffect(() => {
    if (!runId) return;
    seen.current.clear();
    setEvents([]);
    const es = new EventSource(api.workflow.streamUrl(runId), { withCredentials: true });
    es.addEventListener("workflow", (msg) => {
      const data = JSON.parse((msg as MessageEvent).data) as StreamEvent;
      const key = `${data.event}-${data.timestamp}-${data.agent}`;
      if (seen.current.has(key)) return;
      seen.current.add(key);
      setEvents((prev) => [...prev, data].slice(-200));
      if (data.event) notify(data.event);
    });
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);
    return () => es.close();
  }, [runId]);

  return { events, connected };
}
