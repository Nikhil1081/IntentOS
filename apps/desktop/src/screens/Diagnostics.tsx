import type { SystemInfo } from "@intentos/schemas";
import { Button, Notice, Section } from "@intentos/ui";
import { Download, RefreshCw } from "lucide-react";
import { Page } from "../components/Page";
import { download } from "../lib/desktop";
import { bytes } from "../lib/format";
import { useGet, useStore } from "../lib/store";

export function Diagnostics() {
  const sys = useGet<SystemInfo>("/system");
  const log = useGet<string>("/system/log");
  const { online } = useStore();
  const d = sys.data;
  if (!d) return null;
  const rows: [string, string, boolean | null][] = [
    ["Engine", online ? "Connected" : "Not responding", online], ["Database", d.integrity === "ok" ? `Healthy, ${bytes(d.database_bytes)}` : d.integrity, d.integrity === "ok"],
    ["Audit history", d.audit.valid ? `Intact, ${d.audit.records} entries` : `Altered: ${d.audit.reason}`, d.audit.valid],
    ["Credential store", d.keys_persist ? d.credential_store.replace("keyring.backends.", "") : "Not available. Keys last until IntentOS closes.", d.keys_persist],
    ["Document index", `${d.counts.documents} documents, ${d.counts.chunks} passages, ${d.embedder}`, null], ["Recovery storage", `${bytes(d.recovery_bytes)} of removed files`, null], ["Free disk space", bytes(d.disk_free_bytes), d.disk_free_bytes > 1e9],
    ["Version", `${d.version}, database ${d.schema_version}`, null], ["System", d.platform, null], ["Data folder", d.data_dir, null],
  ];
  const text = log.data ?? "";
  return (
    <Page title="Diagnostics" action={<Button onClick={() => { void sys.refetch(); void log.refetch(); }}><RefreshCw />Check again</Button>}>
      {rows.some(([, , ok]) => ok === false) && <div className="mb-6"><Notice>Something needs attention below.</Notice></div>}
      <dl className="mb-10 divide-y divide-line/60 border-y border-line">{rows.map(([k, v, ok]) => <div key={k} className="grid grid-cols-[10rem_minmax(0,1fr)] gap-4 py-2.5"><dt className="text-muted">{k}</dt><dd className={`break-words ${ok === false ? "text-amber" : ""}`}>{v}</dd></div>)}</dl>
      <Section title="Log" hint="API keys are removed before anything is written." action={text && <Button size="sm" onClick={() => download("intentos.log", text, "text/plain")}><Download />Download</Button>}><pre className="max-h-96 overflow-auto rounded bg-well p-4 text-sm whitespace-pre-wrap">{text || "No problems recorded."}</pre></Section>
    </Page>
  );
}
