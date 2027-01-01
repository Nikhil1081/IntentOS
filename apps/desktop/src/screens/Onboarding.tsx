import type { Permissions } from "@intentos/schemas";
import { Button, cn, Field, Input, Select } from "@intentos/ui";
import { FolderPlus, Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { pickFolder } from "../lib/desktop";
import { fileName } from "../lib/format";
import { useAction, useGet, useSaveSettings } from "../lib/store";
import { ProviderPicker } from "./AISettings";
import { foldersFrom, useFolderAccess } from "./Permissions";

const STEPS = ["How it works", "Folders", "AI"];

export function Onboarding() {
  const [step, setStep] = useState(0);
  const [name, setName] = useState("");
  const perms = useGet<Permissions>("/permissions").data;
  const access = useFolderAccess();
  const remove = useAction((ids: number[]) => Promise.all(ids.map((i) => api.del(`/permissions/${i}`))), { refresh: ["/permissions"] });
  const save = useSaveSettings();
  const folders = foldersFrom(perms?.grants ?? []);
  const offered = Object.entries(perms?.known_folders ?? {}).filter(([, p]) => !folders.some((f) => f.path === p));
  return (
    <main className="mx-auto flex min-h-full max-w-2xl flex-col px-6 py-[9vh]">
      <ol aria-label="Setup steps" className="mb-10 flex items-center text-sm">{STEPS.map((s, i) => <li key={s} aria-current={i === step ? "step" : undefined} className={cn("flex items-center", i <= step ? "text-text" : "text-faint")}>{i > 0 && <span aria-hidden className={cn("mx-3 h-0.5 w-10", i <= step ? "bg-teal" : "bg-line")} />}{s}</li>)}</ol>
      {step === 0 && <div className="space-y-8">
        <h1 className="font-display text-5xl">Say it once. See the plan. Then it happens.</h1>
        <ol className="space-y-5">{[["You type an instruction.", "IntentOS turns it into steps, and lists every file it would touch.", "bg-text"], ["Amber means it is waiting for you.", "Nothing changes on your computer until you approve the plan.", "bg-amber"], ["Teal means it is working, or has checked the result.", "Each step is checked afterwards. File changes can be undone.", "bg-teal"]].map(([a, b, c]) => <li key={a} className="grid grid-cols-[1.25rem_1fr] gap-4"><span aria-hidden className={cn("mt-1.5 size-3.5 rounded-full", c)} /><p><strong className="block text-lg">{a}</strong><span className="text-muted">{b}</span></p></li>)}</ol>
        <Field label="Your name (optional)" hint="Used to sign email drafts." className="max-w-sm">{(i) => <Input id={i} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />}</Field>
      </div>}
      {step === 1 && <div className="space-y-6">
        <div><h1 className="font-display text-4xl">Which folders may it use?</h1><p className="mt-2 max-w-prose text-muted">IntentOS sees nothing until you choose. You can change this at any time in Permissions.</p></div>
        <ul className="divide-y divide-line border-y border-line empty:hidden">{folders.map((f) => <li key={f.path} className="flex items-center gap-3 py-2"><span className="min-w-0 flex-1"><strong>{fileName(f.path)}</strong><span className="block truncate text-sm text-muted">{f.path}</span></span>
          <Select aria-label={`Access to ${fileName(f.path)}`} className="w-64" value={f.level} onChange={(e) => access.mutate({ path: f.path, level: e.target.value as "read", ids: f.ids })}><option value="read">Look only</option><option value="write">Look and change</option><option value="delete">Look, change and remove</option></Select>
          <Button variant="quiet" size="icon" aria-label={`Remove ${fileName(f.path)}`} onClick={() => remove.mutate(f.ids)}><Trash2 /></Button></li>)}</ul>
        <div className="flex flex-wrap gap-2">{offered.map(([n, p]) => <Button key={p} onClick={() => access.mutate({ path: p, level: "write" })}><FolderPlus />{n}</Button>)}<Button variant="quiet" onClick={async () => { const path = await pickFolder(); if (path) access.mutate({ path, level: "write" }); }}>Another folder</Button></div>
      </div>}
      {step === 2 && <div className="space-y-6"><div><h1 className="font-display text-4xl">How should it understand you?</h1><p className="mt-2 max-w-prose text-muted">Without AI, IntentOS handles common wording such as “organize my Downloads folder by type”. With AI, you can say things your own way.</p></div><ProviderPicker /></div>}
      <div className="mt-10 flex gap-2">{step > 0 && <Button variant="quiet" onClick={() => setStep(step - 1)}>Back</Button>}
        {step < 2 ? <Button variant="primary" onClick={() => setStep(step + 1)}>Continue</Button> : <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate({ onboarded: true, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, ...(name.trim() ? { name: name.trim() } : {}) })}>Start using IntentOS</Button>}</div>
    </main>
  );
}
