import type { Memory, Settings } from "@intentos/schemas";
import { Button, cn, Field, Input, Notice, Section, Select, Switch } from "@intentos/ui";
import { Trash2 } from "lucide-react";
import { useState } from "react";
import { Page } from "../components/Page";
import { api } from "../lib/api";
import { useAction, useGet, useSaveSettings, useSettings } from "../lib/store";

const PROVIDERS: [Settings["provider"], string, string][] = [
  ["none", "No AI", "Understands common requests offline. Nothing leaves this computer."],
  ["groq", "Groq", "Understands free-form requests and speech. Your instructions are sent to Groq."],
  ["ollama", "Ollama", "Runs a model on this computer. Slower, and needs the Ollama app."],
  ["custom", "Other provider", "Any service with an OpenAI-compatible address."],
];

function Key({ provider, has, persist }: { provider: "groq" | "custom"; has: boolean; persist: boolean }) {
  const [key, setKey] = useState("");
  const save = useAction(() => api.put("/settings/key", { provider, key }), { refresh: ["/settings", "/integrations"], done: "Key stored", then: () => setKey("") });
  const remove = useAction(() => api.del(`/settings/key/${provider}`), { refresh: ["/settings", "/integrations"], done: "Key deleted" });
  return (
    <form onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <Field label="API key" hint={persist ? "Kept in your system's credential store. It is never shown again or written to logs." : "This system has no credential store, so the key is kept only until IntentOS closes."}>
        {(i) => <div className="flex flex-wrap gap-2"><Input id={i} type="password" autoComplete="off" className="min-w-52 flex-1" placeholder={has ? "A key is stored. Paste a new one to replace it." : provider === "groq" ? "gsk_…" : ""} value={key} onChange={(e) => setKey(e.target.value)} />
          <Button type="submit" variant={has ? "default" : "primary"} disabled={key.length < 8 || save.isPending}>Store key</Button>{has && <Button variant="danger" onClick={() => remove.mutate()}>Delete key</Button>}</div>}
      </Field>
    </form>
  );
}

export function ProviderPicker() {
  const s = useSettings();
  const save = useSaveSettings();
  const test = useAction(() => api.post<{ provider: string; model: string; available: boolean; models: string[] }>("/settings/test"));
  if (!s) return null;
  const local = (k: keyof Settings, label: string, hint?: string) => (
    <Field key={k} label={label} hint={hint}>{(i) => <Input id={i} defaultValue={String(s[k])} list={k.endsWith("_model") ? "models" : undefined} onBlur={(e) => e.target.value !== s[k] && save.mutate({ [k]: e.target.value.trim() })} />}</Field>);
  return (
    <>
      <div role="radiogroup" aria-label="AI provider" className="grid gap-x-3 gap-y-2 sm:grid-cols-2">{PROVIDERS.map(([id, name, does]) => (
        <button key={id} type="button" role="radio" aria-checked={s.provider === id} onClick={() => { save.mutate({ provider: id }); test.reset(); }} className={cn("rounded-md px-4 py-3 text-left ring-1 ring-inset", s.provider === id ? "bg-raised ring-2 ring-text" : "ring-line hover:bg-panel")}><strong>{name}</strong><span className="block text-sm text-muted">{does}</span></button>))}</div>
      {s.provider !== "none" && <div key={s.provider} className="mt-6 max-w-2xl space-y-5">
        {s.provider === "groq" && <><Key provider="groq" has={s.has_groq_key} persist={s.keys_persist} /><div className="grid gap-4 sm:grid-cols-2">{local("groq_model", "Model")}{local("whisper_model", "Speech model")}</div></>}
        {s.provider === "ollama" && <div className="grid gap-4 sm:grid-cols-2">{local("ollama_model", "Model", "Download it first, for example: ollama pull llama3.2")}{local("ollama_base_url", "Address")}</div>}
        {s.provider === "custom" && <><div className="grid gap-4 sm:grid-cols-2">{local("custom_base_url", "Address", "Ends in /v1")}{local("custom_model", "Model")}</div><Key provider="custom" has={s.has_custom_key} persist={s.keys_persist} /></>}
        <datalist id="models">{test.data?.models.map((m) => <option key={m} value={m} />)}</datalist>
        <div className="flex flex-wrap items-center gap-4"><Button disabled={test.isPending} onClick={() => test.mutate()}>{test.isPending ? "Testing…" : "Test connection"}</Button>
          {test.data && <span className={test.data.available ? "text-teal" : "text-amber"}>{test.data.available ? `Connected. ${test.data.model} is available.` : `Connected, but ${test.data.model} is not offered. Choose one of ${test.data.models.length} other models.`}</span>}</div>
      </div>}
    </>
  );
}

export function AISettings() {
  const s = useSettings();
  const save = useSaveSettings();
  const memories = useGet<Memory[]>("/memory").data ?? [];
  const [note, setNote] = useState("");
  const [days, setDays] = useState("");
  const remember = useAction(() => api.post("/memory", { content: note, days: days ? Number(days) : null }), { refresh: ["/memory"], then: () => setNote("") });
  const forget = useAction((path: string) => api.del(path), { refresh: ["/memory"] });
  if (!s) return null;
  return (
    <Page title="AI settings" intro="The AI suggests plans. It never runs anything and cannot change permissions.">
      <Section title="Provider"><ProviderPicker /></Section>
      <Section title="Documents"><div className="divide-y divide-line/60">
        <Switch label="Send document text to a cloud provider for summaries" hint="Off: summaries use key sentences picked on this computer. On: the text of documents you ask to summarize is sent to the provider above. Ollama is always local." checked={s.send_documents_to_cloud} onChange={(v) => save.mutate({ send_documents_to_cloud: v })} />
        <div className="grid gap-4 py-4 sm:grid-cols-2"><Field label="Document search" hint="After a change, update your folders in Documents.">{(i) => <Select id={i} value={s.embedder} onChange={(e) => save.mutate({ embedder: e.target.value as Settings["embedder"] })}><option value="local">Built in: matches words and spellings</option><option value="ollama">Ollama: also matches meaning</option></Select>}</Field>
          {s.embedder === "ollama" && <Field label="Embedding model">{(i) => <Input id={i} defaultValue={s.ollama_embed_model} onBlur={(e) => save.mutate({ ollama_embed_model: e.target.value })} />}</Field>}</div>
      </div></Section>
      <Section title="Saved preferences" hint="Short notes the AI sees when it plans, such as “I keep invoices in Documents/Bills”. Only what you write here is remembered." action={memories.length > 1 && <Button size="sm" variant="danger" onClick={() => window.confirm("Delete every saved preference?") && forget.mutate("/memory")}>Delete all</Button>}>
        {s.provider === "none" && <div className="mb-3"><Notice>These need an AI provider. The offline planner does not use them.</Notice></div>}
        <ul className="mb-3">{memories.map((m) => <li key={m.id} className="flex items-center gap-3 py-1"><span className="min-w-0 flex-1">{m.content}</span><span className="text-sm text-muted">{m.expires_at ? `Kept ${m.retention}` : "Kept until deleted"}</span><Button variant="quiet" size="icon" aria-label={`Delete ${m.content}`} onClick={() => forget.mutate(`/memory/${m.id}`)}><Trash2 /></Button></li>)}</ul>
        <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); remember.mutate(); }}><Input aria-label="New preference" className="min-w-52 flex-1" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} placeholder="Something to remember" /><Select aria-label="Keep for" className="w-44" value={days} onChange={(e) => setDays(e.target.value)}><option value="">Until I delete it</option><option value="30">For 30 days</option><option value="365">For a year</option></Select><Button type="submit" disabled={!note.trim()}>Save</Button></form>
      </Section>
      <Section title="You"><div className="grid max-w-2xl gap-4 sm:grid-cols-2"><Field label="Your name" hint="Used to sign email drafts.">{(i) => <Input id={i} defaultValue={s.name} maxLength={80} onBlur={(e) => e.target.value !== s.name && save.mutate({ name: e.target.value })} />}</Field><Field label="Time zone">{(i) => <Input id={i} defaultValue={s.timezone} placeholder={Intl.DateTimeFormat().resolvedOptions().timeZone} onBlur={(e) => e.target.value && e.target.value !== s.timezone && save.mutate({ timezone: e.target.value })} />}</Field></div></Section>
    </Page>
  );
}
