import type { Permissions, TaskSummary, WorkflowSummary } from "@intentos/schemas";
import { Button, cn, Tip } from "@intentos/ui";
import { ArrowUp, Mic, Paperclip, Square, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Run } from "../components/Run";
import { api, inDesktopApp } from "../lib/api";
import { onFilesDropped, pickFiles } from "../lib/desktop";
import { ago, fileName, STATUS, TONE } from "../lib/format";
import { useAction, useGet, useSettings, useStore } from "../lib/store";

function useVoice(onText: (t: string) => void) {
  const { toast } = useStore();
  const [state, setState] = useState<"idle" | "recording" | "working">("idle");
  const rec = useRef<MediaRecorder | null>(null);
  const toggle = async () => {
    if (rec.current?.state === "recording") return rec.current.stop();
    let stream: MediaStream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch { return toast("IntentOS cannot use the microphone. Allow it in your system's privacy settings.", "red"); }
    const parts: Blob[] = [];
    const r = (rec.current = new MediaRecorder(stream));
    r.ondataavailable = (e) => parts.push(e.data);
    r.onstop = async () => {
      for (const t of stream.getTracks()) t.stop();
      setState("working");
      const form = new FormData();
      form.append("file", new Blob(parts, { type: r.mimeType }), "speech.webm");
      try { onText((await api.post<{ text: string }>("/voice/transcribe", form)).text); } catch (e) { toast((e as Error).message, "red"); }
      setState("idle");
    };
    r.start();
    setState("recording");
    setTimeout(() => r.state === "recording" && r.stop(), 60_000);
  };
  return { state, toggle };
}

/** Suggestions come from what is set up on this computer, so each of them can run. */
function useSuggestions(): string[] {
  const p = useGet<Permissions>("/permissions").data;
  const w = useGet<WorkflowSummary[]>("/workflows").data;
  return useMemo(() => {
    if (!p) return [];
    const folders = [...new Set(p.grants.filter((g) => g.resource_type === "folder").map((g) => fileName(g.resource)))];
    const first = folders.find((f) => f === "Downloads") ?? folders[0] ?? "Downloads";
    const out = [`Organize my ${first} folder by file type`, `Find duplicate files in ${first}`, "Generate a weekly productivity report", "Prepare an email with my résumé attached", "Remind me tomorrow at 9am to follow up on applications"];
    if (w?.[0]) out.unshift(`Run my ${w[0].name} workflow`);
    if (p.workspaces[0]) out.unshift(`Open my ${p.workspaces[0].name} workspace`);
    return out.slice(0, 6);
  }, [p, w]);
}

export function Command() {
  const { param, go } = useStore();
  const settings = useSettings();
  const [text, setText] = useState("");
  const [files, setFiles] = useState<string[]>([]);
  const area = useRef<HTMLTextAreaElement>(null);
  const recent = useGet<TaskSummary[]>("/tasks?limit=6").data ?? [];
  const suggestions = useSuggestions();
  const voice = useVoice((t) => { setText((x) => (x ? `${x} ${t}` : t)); area.current?.focus(); });
  const submit = useAction((prompt: string) => api.post<TaskSummary>("/tasks", { prompt, attachments: files }), { refresh: ["/tasks"], then: (t) => { setText(""); setFiles([]); go("command", t.id); } });
  const send = (p = text) => { if (p.trim() && !submit.isPending) submit.mutate(p); };
  const typed = text.trim().toLowerCase();
  const matches = typed.length > 1 ? [...new Set([...suggestions, ...recent.map((r) => r.prompt)])].filter((s) => s.toLowerCase().includes(typed) && s.toLowerCase() !== typed).slice(0, 3) : [];

  useEffect(() => { const off = onFilesDropped((p) => setFiles((f) => [...new Set([...f, ...p])])); return () => void off.then((f) => f()); }, []);
  useEffect(() => { const el = area.current; if (el) { el.style.height = "auto"; el.style.height = `${Math.min(el.scrollHeight, 200)}px`; } }, [text]);

  return (
    <div className={cn("mx-auto max-w-3xl px-5 pb-10 sm:px-8", param ? "pt-8" : "pt-[12vh]")}>
      {!param && <h1 className="mb-6 font-display text-4xl sm:text-5xl">What should happen?</h1>}
      <form onSubmit={(e) => { e.preventDefault(); send(); }} className="rounded-lg bg-panel ring-1 ring-line focus-within:ring-2 focus-within:ring-amber">
        <label htmlFor="prompt" className="sr-only">Instruction</label>
        <textarea id="prompt" ref={area} autoFocus rows={1} value={text} maxLength={4000} placeholder={param ? "Next instruction" : "Organize my Downloads folder by file type"}
          onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); } }}
          className="block w-full resize-none bg-transparent px-5 pt-4 pb-1 text-lg outline-none placeholder:text-faint" />
        {files.length > 0 && <ul className="flex flex-wrap gap-2 px-4 pt-2">{files.map((f) => (
          <li key={f} title={f} className="flex items-center gap-1 rounded bg-raised py-1 pr-1 pl-2.5 text-sm">{fileName(f)}<button type="button" aria-label={`Remove ${fileName(f)}`} className="p-1 text-muted hover:text-text" onClick={() => setFiles(files.filter((x) => x !== f))}><X className="size-3.5" /></button></li>))}</ul>}
        <div className="flex items-center gap-1 p-2">
          <Tip text={inDesktopApp() ? "Choose files, or drop them anywhere" : "Attach files"}><Button variant="quiet" size="icon" aria-label="Attach files" onClick={async () => { const p = await pickFiles(); setFiles((f) => [...new Set([...f, ...p])]); }}><Paperclip /></Button></Tip>
          <Tip text={settings?.has_groq_key && settings.provider === "groq" ? "Speak an instruction" : "Voice input needs Groq. Set it up in AI settings."}>
            <Button variant="quiet" size="icon" aria-label={voice.state === "recording" ? "Stop recording" : "Speak an instruction"} disabled={voice.state === "working"} onClick={() => (settings?.has_groq_key && settings.provider === "groq" ? voice.toggle() : go("ai"))} className={voice.state === "recording" ? "text-red" : ""}>{voice.state === "recording" ? <Square /> : <Mic />}</Button></Tip>
          <span className="px-2 text-sm text-muted" role="status">{voice.state === "recording" ? "Listening" : voice.state === "working" ? "Writing down what you said" : settings?.provider === "none" ? "Offline: common requests only" : ""}</span>
          <Button type="submit" variant="primary" size="icon" className="ml-auto" aria-label="Plan this" disabled={!text.trim() || submit.isPending}><ArrowUp /></Button>
        </div>
      </form>
      {matches.length > 0 && <ul aria-label="Suggestions" className="mt-1 px-2">{matches.map((s) => <li key={s}><button type="button" className="w-full rounded px-3 py-1.5 text-left text-muted hover:bg-panel hover:text-text" onClick={() => send(s)}>{s}</button></li>)}</ul>}

      {param ? <div className="mt-10"><Run key={param} id={param} /></div> : (
        <div className="mt-10 grid gap-10 sm:grid-cols-2">
          <section><h2 className="mb-2 font-display text-lg">Try one of these</h2>
            <ul>{suggestions.map((s) => <li key={s}><button type="button" onClick={() => { setText(s); area.current?.focus(); }} className="-mx-2 w-full rounded px-2 py-1.5 text-left text-muted hover:bg-panel hover:text-text">{s}</button></li>)}</ul></section>
          {recent.length > 0 && <section><h2 className="mb-2 font-display text-lg">Recent</h2>
            <ul>{recent.map((t) => <li key={t.id}><button type="button" onClick={() => go("command", t.id)} className="-mx-2 grid w-full grid-cols-[minmax(0,1fr)_auto] gap-3 rounded px-2 py-1.5 text-left hover:bg-panel"><span className="truncate">{t.prompt}</span><span className={cn("text-sm", TONE[STATUS[t.status].tone])} title={ago(t.created_at)}>{STATUS[t.status].label}</span></button></li>)}</ul></section>}
        </div>)}
    </div>
  );
}
