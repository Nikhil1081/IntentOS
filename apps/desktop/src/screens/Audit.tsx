import type { AuditCheck, AuditRow } from "@intentos/schemas";
import { Button, cn, Input, Notice } from "@intentos/ui";
import { Download } from "lucide-react";
import { useDeferredValue, useState } from "react";
import { Page } from "../components/Page";
import { api } from "../lib/api";
import { download } from "../lib/desktop";
import { useGet } from "../lib/store";

const tone = (r: string) => (["ok", "started"].includes(r) ? "text-muted" : ["cancelled", "retrying", "skipped", "partial"].includes(r) ? "text-amber" : "text-red");

export function Audit() {
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(100);
  const term = useDeferredValue(q);
  const { data } = useGet<AuditRow[]>(`/audit?limit=${limit}&q=${encodeURIComponent(term)}`);
  const check = useGet<AuditCheck>("/audit/verify");
  const c = check.data;
  return (
    <Page title="Audit history" intro="A record of every decision and action. Each entry is signed together with the one before it, so edits and deletions show up." action={<Button onClick={async () => download("intentos-audit.json", JSON.stringify(await api.get("/audit?limit=500"), null, 2))}><Download />Export latest 500</Button>}>
      {c && <div className="mb-5"><Notice tone={c.valid ? "teal" : "red"} action={<Button size="sm" onClick={() => void check.refetch()}>Check again</Button>}>{c.valid ? `All ${c.records.toLocaleString()} entries are intact.` : `The history was altered near entry ${c.broken_at}: ${c.reason}.`}</Notice></div>}
      <Input type="search" aria-label="Search the history" placeholder="Search actions, files or results" value={q} onChange={(e) => setQ(e.target.value)} className="mb-4 max-w-md" />
      <div className="overflow-x-auto">
        <table className="w-full min-w-[42rem] text-left text-sm">
          <thead className="text-muted"><tr className="border-b border-line">{["Time", "By", "Action", "What", "Result"].map((h) => <th key={h} scope="col" className="py-2 pr-4 font-normal">{h}</th>)}</tr></thead>
          <tbody>{data?.map((r) => (
            <tr key={r.seq} className="border-b border-line/50 align-top"><td className="py-2 pr-4 whitespace-nowrap text-muted tabular-nums">{new Date(r.timestamp).toLocaleString()}</td><td className="pr-4 pt-2">{r.actor}</td><td className="pr-4 pt-2 whitespace-nowrap">{r.action}</td>
              <td className="max-w-md pt-2 pr-4 break-words">{r.resource}{typeof r.details.reason === "string" && <span className="block text-muted">{r.details.reason}</span>}</td><td className={cn("pt-2 whitespace-nowrap", tone(r.result))}>{r.result.replaceAll("_", " ")}</td></tr>))}</tbody>
        </table>
      </div>
      {data?.length === 0 && <p className="py-6 text-muted">No entries match.</p>}
      {(data?.length ?? 0) >= limit && limit < 500 && <Button variant="quiet" className="mt-3" onClick={() => setLimit(500)}>Show up to 500</Button>}
    </Page>
  );
}
