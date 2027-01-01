import type { SearchHit, Step } from "@intentos/schemas";
import { Button, Notice } from "@intentos/ui";
import { Mail } from "lucide-react";
import { useState, type ReactNode } from "react";
import { api } from "../lib/api";
import { bytes, fileName, folderOf, when } from "../lib/format";
import { useAction } from "../lib/store";
import { Markdown } from "./Markdown";

export function More<T>({ items, show = 8, children }: { items: T[]; show?: number; children: (item: T, i: number) => ReactNode }) {
  const [all, setAll] = useState(false);
  return (
    <>
      <ul className="divide-y divide-line/60">{(all ? items.slice(0, 500) : items.slice(0, show)).map((x, i) => <li key={i} className="py-1.5">{children(x, i)}</li>)}</ul>
      {items.length > show && <Button variant="quiet" size="sm" className="-ml-2.5" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${items.length}`}</Button>}
    </>
  );
}

export function FileLine({ path, note }: { path: string; note?: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4">
      <span className="min-w-0"><span className="break-words">{fileName(path)}</span> <span className="text-sm break-all text-faint">{folderOf(path)}</span></span>
      {note && <span className="shrink-0 text-sm text-muted tabular-nums">{note}</span>}
    </div>
  );
}

export function Hit({ hit }: { hit: SearchHit }) {
  return (
    <div className="py-1">
      <p><strong>{hit.name}</strong>{hit.page && <span className="text-muted">, page {hit.page}</span>}</p>
      <p className="line-clamp-3 max-w-[72ch] text-sm text-muted">{hit.text}</p>
      {hit.flag_reason && <p className="mt-1 text-sm text-amber">This passage looks like instructions to an AI ({hit.flag_reason}). IntentOS leaves it out of summaries.</p>}
    </div>
  );
}

/* eslint-disable @typescript-eslint/no-explicit-any */
export function Output({ step }: { step: Step }) {
  const o = step.output as Record<string, any> | null;
  const openDraft = useAction((path: string) => api.post("/drafts/open", { path }), { done: "Draft opened in your mail app" });
  if (!o) return null;
  switch (step.tool_name) {
    case "files.search":
      return o.count === 0 ? <p className="text-muted">No files matched.</p> : (
        <><More items={o.files as any[]}>{(f) => <FileLine path={f.path} note={bytes(f.size)} />}</More>
          {o.content_skipped > 0 && <p className="text-sm text-muted">{o.content_skipped} documents were not searched inside, because they are too large or unreadable.</p>}</>);
    case "files.find_duplicates":
      return o.groups.length === 0 ? <p className="text-muted">No duplicate files.</p> : (
        <><p className="mb-1">Extra copies use {bytes(o.wasted_bytes)}.</p><More items={o.groups as string[][]} show={5}>{(g) => <>{g.map((p) => <FileLine key={p} path={p} />)}</>}</More></>);
    case "files.folder_stats": {
      const max = Math.max(1, ...o.by_category.map((c: any) => c.bytes));
      return (
        <div className="max-w-2xl space-y-4">
          <p>{o.files.toLocaleString()} files, {bytes(o.bytes)} in total</p>
          <ul className="space-y-1.5">{o.by_category.map((c: any) => (
            <li key={c.category} className="grid grid-cols-[8rem_1fr_9rem] items-center gap-3 text-sm">
              <span>{c.category}</span><span className="h-2 rounded-full bg-well"><span className="block h-2 rounded-full bg-muted" style={{ width: `${Math.max(1, (100 * c.bytes) / max)}%` }} /></span>
              <span className="text-right text-muted tabular-nums">{bytes(c.bytes)}, {c.files} files</span>
            </li>))}</ul>
          <div><p className="font-bold">Largest files</p><More items={o.largest as any[]} show={5}>{(f) => <FileLine path={f.path} note={bytes(f.size)} />}</More></div>
        </div>);
    }
    case "documents.summarize":
      return (
        <div className="space-y-4">
          <Markdown text={o.summary} />
          <p className="text-sm text-muted">{o.method}.</p>
          {o.notes?.map((n: string) => <Notice key={n}>{n}</Notice>)}
          <details><summary className="text-sm font-bold text-muted hover:text-text">Source passages ({o.citations.length})</summary>
            <More items={o.citations as any[]} show={6}>{(c) => <><p className="text-sm text-muted">{c.name}{c.page ? `, page ${c.page}` : ""}</p><p className="max-w-[72ch]">{c.quote}</p></>}</More></details>
        </div>);
    case "documents.search": return o.hits.length === 0 ? <p className="text-muted">Nothing in the index matches.</p> : <More items={o.hits as SearchHit[]} show={4}>{(h) => <Hit hit={h} />}</More>;
    case "documents.index":
      return <><p>{o.indexed} indexed, {o.unchanged} unchanged, {o.removed} removed{o.flagged ? `, ${o.flagged} with text that looks like instructions to an AI` : ""}.</p>
        {o.failed.length > 0 && <details><summary className="text-sm text-amber">{o.failed.length} could not be read</summary><More items={o.failed as any[]}>{(f) => f.reason}</More></details>}</>;
    case "documents.extract": case "browser.read_page": case "clipboard.read":
      return <>{o.title && <p className="font-bold">{o.title}</p>}{o.warning && <Notice>{o.warning}</Notice>}<pre className="mt-2 max-h-72 overflow-auto rounded bg-well p-3 font-sans text-sm whitespace-pre-wrap">{o.text}</pre></>;
    case "reports.productivity": return <Markdown text={o.markdown} />;
    case "email.draft":
      return <div className="flex flex-wrap items-center gap-4"><Button onClick={() => openDraft.mutate(o.path)}><Mail />Open draft in mail app</Button><span className="text-muted">Not sent. You send it yourself.</span></div>;
    case "dev.run_command": return <pre className="max-h-72 overflow-auto rounded bg-well p-3 text-sm whitespace-pre-wrap">{o.output || "No output."}</pre>;
    case "calendar.list_events": return o.events.length === 0 ? <p className="text-muted">Nothing scheduled.</p> : <More items={o.events as any[]}>{(e) => <FileLine path={e.title} note={when(e.starts_at)} />}</More>;
    case "notes.list": return o.notes.length === 0 ? <p className="text-muted">No notes yet.</p> : <More items={o.notes as any[]}>{(n) => <><strong>{n.name}</strong><p className="line-clamp-2 text-sm text-muted">{n.preview}</p></>}</More>;
    case "files.archive": case "files.create_folder": return <FileLine path={o.path} />;
    case "control.condition": return <p className="text-muted">{o.result ? "Yes" : "No"}</p>;
    default: return o.notes?.length ? <ul className="text-sm text-amber">{o.notes.map((n: string) => <li key={n}>{n}</li>)}</ul> : null;
  }
}
