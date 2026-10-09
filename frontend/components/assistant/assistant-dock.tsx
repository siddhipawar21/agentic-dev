"use client";

import { useMemo, useState } from "react";
import { Mic, Send, Sparkles, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { routeFromTranscript } from "@/lib/voice-commands";
import { usePathname, useRouter } from "next/navigation";

type SpeechRec = {
  start: () => void;
  stop: () => void;
  onresult: ((ev: { results: { 0: { 0: { transcript: string } } } }) => void) | null;
  onend: (() => void) | null;
  lang: string;
  continuous: boolean;
  interimResults: boolean;
};

function getRecognizer(): SpeechRec | null {
  if (typeof window === "undefined") return null;
  const Ctor = (window as unknown as { webkitSpeechRecognition?: new () => SpeechRec; SpeechRecognition?: new () => SpeechRec })
    .SpeechRecognition ||
    (window as unknown as { webkitSpeechRecognition?: new () => SpeechRec }).webkitSpeechRecognition;
  if (!Ctor) return null;
  return new Ctor();
}

export function AssistantDock() {
  const [open, setOpen] = useState(false);
  const [listening, setListening] = useState(false);
  const [transcript, setTranscript] = useState("");
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<{ role: "user" | "assistant"; text: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const router = useRouter();
  const path = usePathname();
  const runId = useMemo(() => {
    const m = path.match(/\/runs\/([^/]+)/);
    return m?.[1];
  }, [path]);

  async function send(text: string) {
    const value = text.trim();
    if (!value) return;
    setMessages((m) => [...m, { role: "user", text: value }]);
    setInput("");
    const dest = routeFromTranscript(value);
    if (dest && /open|show|start|go/.test(value.toLowerCase())) {
      router.push(dest);
    }
    if (value.toLowerCase().includes("stop") && runId) {
      await api.workflow.cancel(runId);
    }
    setBusy(true);
    try {
      const res = await api.assistant({ message: value, run_id: runId });
      setMessages((m) => [...m, { role: "assistant", text: res.reply }]);
      speak(res.reply);
    } catch (err) {
      setMessages((m) => [...m, { role: "assistant", text: err instanceof Error ? err.message : "Assistant unavailable" }]);
    } finally {
      setBusy(false);
    }
  }

  function listen() {
    const rec = getRecognizer();
    if (!rec) {
      setMessages((m) => [
        ...m,
        { role: "assistant", text: "Web Speech API is not available in this browser. Type a command instead. An external speech provider can be configured later." },
      ]);
      return;
    }
    rec.lang = "en-US";
    rec.continuous = false;
    rec.interimResults = false;
    rec.onresult = (ev) => {
      const t = ev.results[0][0].transcript;
      setTranscript(t);
      void send(t);
    };
    rec.onend = () => setListening(false);
    setListening(true);
    rec.start();
  }

  function speak(text: string) {
    if (typeof window === "undefined" || !window.speechSynthesis) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const u = new SpeechSynthesisUtterance(text.slice(0, 400));
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(u);
  }

  return (
    <>
      <button
        type="button"
        aria-label="Open AI assistant"
        onClick={() => setOpen(true)}
        className="fixed bottom-4 right-4 z-50 flex h-11 w-11 items-center justify-center rounded-lg border border-border bg-card text-foreground shadow-sm sm:bottom-6 sm:right-6"
      >
        <Sparkles className="h-5 w-5" />
      </button>
      {open && (
        <aside className="fixed bottom-20 left-4 right-4 z-50 flex h-[min(480px,calc(100dvh-7rem))] max-h-[calc(100dvh-7rem)] w-auto flex-col rounded-xl border border-border bg-card shadow-sm sm:left-auto sm:right-6 sm:w-[min(100%-2rem,380px)]">
          <div className="flex items-center justify-between border-b border-border px-4 py-3">
            <div>
              <p className="text-sm font-semibold">AI Assistant</p>
              <p className="text-xs text-muted-foreground">Grounded in workflow memory · voice optional</p>
            </div>
            <Button variant="ghost" size="icon" onClick={() => setOpen(false)} aria-label="Close assistant">
              <X className="h-4 w-4" />
            </Button>
          </div>
          <div className="flex-1 space-y-3 overflow-y-auto p-4 text-sm">
            {messages.length === 0 && (
              <p className="text-muted-foreground">Ask why a run failed, what the reviewer said, or say “start a new project”.</p>
            )}
            {messages.map((m, i) => (
              <div key={i} className={m.role === "user" ? "text-right" : ""}>
                <div className={`inline-block max-w-[90%] rounded-xl px-3 py-2 ${m.role === "user" ? "bg-primary text-primary-foreground" : "bg-muted"}`}>
                  {m.text}
                </div>
              </div>
            ))}
            {listening && <p className="text-xs text-muted-foreground">Listening… {transcript}</p>}
            {busy && <p className="text-xs text-muted-foreground">Thinking from stored facts…</p>}
          </div>
          <form
            className="flex gap-2 border-t border-border p-3"
            onSubmit={(e) => {
              e.preventDefault();
              void send(input);
            }}
          >
            <Button type="button" variant="outline" size="icon" aria-label="Voice input" onClick={listen}>
              <Mic className="h-4 w-4" />
            </Button>
            <input
              className="h-10 min-w-0 flex-1 rounded-lg border border-border bg-background px-3 text-sm"
              placeholder="Ask about this platform…"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              aria-label="Assistant message"
            />
            <Button type="submit" size="icon" aria-label="Send">
              <Send className="h-4 w-4" />
            </Button>
          </form>
        </aside>
      )}
    </>
  );
}
