import type { Grant, Permissions as P } from "@intentos/schemas";
import { Button, Checkbox, Dialog, Field, Input, Section, Select, Switch, Textarea } from "@intentos/ui";
import { FolderPlus, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Page } from "../components/Page";
import { api } from "../lib/api";
import { pickFiles, pickFolder } from "../lib/desktop";
import { fileName } from "../lib/format";
import { useAction, useGet, useSaveSettings, useSettings } from "../lib/store";

const LEVELS = { read: "Look only", write: "Look and change", delete: "Look, change and remove" } as const;
type Level = keyof typeof LEVELS;
const RANK: Level[] = ["read", "write", "delete"];

/** One row per folder, showing its highest access level. */
export function foldersFrom(grants: Grant[]): { path: string; level: Level; session: boolean; ids: number[] }[] {
  const by = Map.groupBy(grants.filter((g) => g.resource_type === "folder"), (g) => g.resource);
  return [...by].map(([path, gs]) => ({ path, ids: gs.map((g) => g.id), session: gs.every((g) => g.scope === "session"), level: RANK.findLast((l) => gs.some((g) => g.capability === l))! }));
}

export function useFolderAccess() {
  return useAction(async ({ path, level, ids = [] }: { path: string; level: Level; ids?: number[] }) => {
    const added = await api.post<Grant>("/permissions", { resource_type: "folder", resource: path, capability: level });
    await Promise.all(ids.filter((i) => i !== added.id).map((i) => api.del(`/permissions/${i}`)));
  }, { refresh: ["/permissions"] });
}

type Form = "app" | "command" | "workspace" | "site" | null;

export function Permissions() {
  const { data } = useGet<P>("/permissions");
  const settings = useSettings();
  const save = useSaveSettings();
  const [form, setForm] = useState<Form>(null);
  const [f, setF] = useState<Record<string, string>>({});
  const [apps, setApps] = useState<string[]>([]);
  const access = useFolderAccess();
  const remove = useAction((paths: string[]) => Promise.all(paths.map((p) => api.del(p))), { refresh: ["/permissions", "/documents"] });
  const close = () => { setForm(null); setF({}); setApps([]); };
  const add = useAction(() => {
    if (form === "app") return api.post("/applications", { name: f.name, path: f.path });
    if (form === "command") return api.post("/commands", { name: f.name, argv: f.argv.split("\n").map((x) => x.trim()).filter(Boolean), cwd: f.cwd });
    if (form === "workspace") return api.post("/workspaces", { name: f.name, app_ids: apps });
    return api.post("/permissions", { resource_type: "domain", resource: f.name, capability: "navigate" });
  }, { refresh: ["/permissions", "/integrations"], done: "Added", then: close });
  if (!data || !settings) return null;
  const sites = data.grants.filter((g) => g.resource_type === "domain");
  const clip = (c: string) => data.grants.find((g) => g.resource_type === "clipboard" && g.capability === c);
  const text = (k: string) => ({ value: f[k] ?? "", onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }), required: true });
  const row = (key: string, title: string, detail: string, path: string) => (
    <li key={key} className="flex items-center gap-3 py-1.5"><span className="min-w-0 flex-1"><strong>{title}</strong> <span className="text-sm break-all text-muted">{detail}</span></span><Button variant="quiet" size="icon" aria-label={`Remove ${title}`} onClick={() => remove.mutate([path])}><Trash2 /></Button></li>);
  return (
    <Page title="Permissions" intro="IntentOS can only reach what is listed here. These rules are enforced by code, not by the AI.">
      <Section title="Overall"><div className="divide-y divide-line/60">
        <Switch label="Read-only mode" hint="Nothing can be changed, opened, drafted or run." checked={settings.read_only} onChange={(read_only) => save.mutate({ read_only })} />
        <Switch label="Run look-only plans without asking" hint="Plans that only read, such as searches and summaries, start straight away. Every other plan waits for you." checked={settings.auto_run_read_only_plans} onChange={(auto_run_read_only_plans) => save.mutate({ auto_run_read_only_plans })} />
      </div></Section>
      <Section title="Folders" action={<Button size="sm" onClick={async () => { const path = await pickFolder(); if (path) access.mutate({ path, level: "write" }); }}><FolderPlus />Add a folder</Button>}>
        {foldersFrom(data.grants).length === 0 && <p className="text-muted">No folders yet, so IntentOS cannot see any of your files.</p>}
        <ul className="divide-y divide-line/60">{foldersFrom(data.grants).map((g) => (
          <li key={g.path} className="flex flex-wrap items-center gap-3 py-2"><span className="min-w-40 flex-1"><strong>{fileName(g.path)}</strong> <span className="text-sm break-all text-muted">{g.path}{g.session ? ", until IntentOS closes" : ""}</span></span>
            <Select aria-label={`Access to ${fileName(g.path)}`} className="w-64" value={g.level} onChange={(e) => access.mutate({ path: g.path, level: e.target.value as Level, ids: g.ids })}>{Object.entries(LEVELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>
            <Button variant="quiet" size="icon" aria-label={`Remove access to ${fileName(g.path)}`} onClick={() => remove.mutate(g.ids.map((i) => `/permissions/${i}`))}><Trash2 /></Button></li>))}</ul>
      </Section>
      <Section title="Applications" hint="Only programs on this list can be opened." action={<div className="flex gap-2">{data.applications.length > 0 && <Button size="sm" variant="quiet" onClick={() => setForm("workspace")}><Plus />Workspace</Button>}<Button size="sm" onClick={() => setForm("app")}><Plus />Application</Button></div>}>
        {data.applications.length === 0 && <p className="text-muted">None added.</p>}
        <ul>{data.applications.map((a) => row(a.id, a.name, a.path, `/allowlist/applications/${a.id}`))}</ul>
        {data.workspaces.length > 0 && <><h3 className="mt-4 font-display">Workspaces</h3><ul>{data.workspaces.map((w) => row(w.id, w.name, w.app_ids.map((i) => data.applications.find((a) => a.id === i)?.name ?? i).join(", "), `/allowlist/workspaces/${w.id}`))}</ul></>}
      </Section>
      <Section title="Commands" hint="Fixed commands you have written. The AI can choose one, but cannot change it or write its own." action={<Button size="sm" onClick={() => setForm("command")}><Plus />Command</Button>}>
        {data.commands.length === 0 && <p className="text-muted">None added.</p>}
        <ul>{data.commands.map((c) => row(c.id, c.name, `${c.argv.join(" ")} in ${c.cwd}`, `/allowlist/commands/${c.id}`))}</ul>
      </Section>
      <Section title="Websites" hint="Sites IntentOS may open or read, including their subdomains." action={<Button size="sm" onClick={() => setForm("site")}><Plus />Website</Button>}>
        {sites.length === 0 && <p className="text-muted">None added.</p>}
        <ul>{sites.map((g) => row(String(g.id), g.resource, "", `/permissions/${g.id}`))}</ul>
      </Section>
      <Section title="Clipboard"><div className="divide-y divide-line/60">{([["write", "Copy text to the clipboard", undefined], ["read", "Read the clipboard", "You also confirm each time, because it can hold passwords."]] as const).map(([c, label, hint]) => (
        <Switch key={c} label={label} hint={hint} checked={!!clip(c)} onChange={(on) => (on ? api.post("/permissions", { resource_type: "clipboard", resource: "text", capability: c }) : api.del(`/permissions/${clip(c)!.id}`))} />))}</div></Section>

      <Dialog open={form !== null} onClose={close} title={{ app: "Add an application", command: "Add a command", workspace: "Add a workspace", site: "Add a website" }[form ?? "app"]}>
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
          <Field label={form === "site" ? "Domain" : "Name"}>{(i) => <Input id={i} placeholder={{ app: "VS Code", command: "Run tests", workspace: "Development", site: "example.com" }[form ?? "app"]} {...text("name")} />}</Field>
          {form === "app" && <Field label="Program file" hint="For example C:\Program Files\Microsoft VS Code\Code.exe">{(i) => <div className="flex gap-2"><Input id={i} {...text("path")} /><Button onClick={async () => { const [path] = await pickFiles(false); if (path) setF((x) => ({ ...x, path })); }}>Browse</Button></div>}</Field>}
          {form === "command" && <><Field label="Program and arguments" hint="One per line. No shell is involved, so pipes and && do not work.">{(i) => <Textarea id={i} placeholder={"npm\nrun\ntest"} {...text("argv")} />}</Field>
            <Field label="Folder to run in">{(i) => <div className="flex gap-2"><Input id={i} {...text("cwd")} /><Button onClick={async () => { const cwd = await pickFolder(); if (cwd) setF((x) => ({ ...x, cwd })); }}>Browse</Button></div>}</Field></>}
          {form === "workspace" && <fieldset className="space-y-2"><legend className="mb-1 text-sm font-bold">Opens</legend>{data.applications.map((a) => <Checkbox key={a.id} checked={apps.includes(a.id)} onChange={(v) => setApps(v ? [...apps, a.id] : apps.filter((x) => x !== a.id))}>{a.name}</Checkbox>)}</fieldset>}
          <Button type="submit" variant="primary" disabled={add.isPending || (form === "workspace" && !apps.length)}>Add</Button>
        </form>
      </Dialog>
    </Page>
  );
}
