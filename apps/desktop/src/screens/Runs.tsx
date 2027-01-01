import type { TaskSummary } from "@intentos/schemas";
import { Button, cn, Empty, Input, Select } from "@intentos/ui";
import { useDeferredValue, useState } from "react";
import { Page } from "../components/Page";
import { Run } from "../components/Run";
import { ago, STATUS, TONE } from "../lib/format";
import { useGet, useStore } from "../lib/store";

export function Runs() {
  const { param, go } = useStore();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [limit, setLimit] = useState(50);
  const term = useDeferredValue(q);
  const { data: tasks } = useGet<TaskSummary[]>(`/tasks?limit=${limit}&q=${encodeURIComponent(term)}${status ? `&status=${status}` : ""}`);
  const selected = param ?? tasks?.[0]?.id ?? null;
  return (
    <Page title="Timeline" intro="Every task, with each step it took and what was checked.">
      <div className="mb-5 flex gap-2">
        <Input type="search" aria-label="Search tasks" placeholder="Search tasks" value={q} onChange={(e) => setQ(e.target.value)} className="max-w-sm" />
        <Select aria-label="Filter by state" value={status} onChange={(e) => setStatus(e.target.value)} className="w-44"><option value="">All tasks</option>{Object.entries(STATUS).filter(([k]) => !["CREATED", "PLANNING", "VERIFYING", "RECOVERED"].includes(k)).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</Select>
      </div>
      {tasks?.length === 0 ? <Empty title={q || status ? "No tasks match" : "No tasks yet"}>{q || status ? "Try other words, or show all tasks." : "Give IntentOS an instruction and it will appear here."}</Empty> : (
        <div className="grid items-start gap-8 lg:grid-cols-[19rem_minmax(0,1fr)]">
          <div className="max-h-64 overflow-y-auto border-t border-line lg:sticky lg:top-0 lg:max-h-[78vh]">
            <ul>{tasks?.map((t) => (
              <li key={t.id}><button type="button" aria-current={t.id === selected} onClick={() => go("runs", t.id)} className={cn("w-full border-b border-line/60 px-3 py-2.5 text-left", t.id === selected ? "bg-raised" : "hover:bg-panel")}>
                <span className="line-clamp-2">{t.prompt}</span><span className="flex justify-between text-sm"><span className={TONE[STATUS[t.status].tone]}>{STATUS[t.status].label}</span><span className="text-faint">{ago(t.created_at)}</span></span></button></li>))}</ul>
            {(tasks?.length ?? 0) >= limit && limit < 200 && <Button variant="quiet" className="w-full" onClick={() => setLimit(limit + 50)}>Show more</Button>}
          </div>
          <div className="min-w-0">{selected && <Run key={selected} id={selected} />}</div>
        </div>)}
    </Page>
  );
}
