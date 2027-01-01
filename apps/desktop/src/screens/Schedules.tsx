import type { CalendarEvent, Reminder, Schedule, WorkflowSummary } from "@intentos/schemas";
import { Button, Checkbox, Dialog, Empty, Field, Input, Notice, Section, Select, Switch } from "@intentos/ui";
import { CalendarPlus, Download, Trash2 } from "lucide-react";
import { useState } from "react";
import { Page } from "../components/Page";
import { api } from "../lib/api";
import { download } from "../lib/desktop";
import { describeCron, when } from "../lib/format";
import { useAction, useGet, useStore } from "../lib/store";

function NewSchedule({ workflows, onClose }: { workflows: WorkflowSummary[]; onClose: () => void }) {
  const [repeat, setRepeat] = useState("day");
  const [time, setTime] = useState("09:00");
  const [day, setDay] = useState("1");
  const [unattended, setUnattended] = useState(false);
  const [workflow, setWorkflow] = useState(workflows[0].id);
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const [h, m] = time.split(":").map(Number);
  const cron = { hour: `${m} * * * *`, day: `${m} ${h} * * *`, weekday: `${m} ${h} * * 1-5`, week: `${m} ${h} * * ${day}`, month: `${m} ${h} ${day} * *` }[repeat]!;
  const add = useAction(() => api.post("/schedules", { workflow_id: workflow, schedule: cron, timezone: zone, unattended }), { refresh: ["/schedules"], done: "Schedule added", then: onClose });
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
      <Field label="Workflow">{(i) => <Select id={i} value={workflow} onChange={(e) => setWorkflow(e.target.value)}>{workflows.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</Select>}</Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Repeat">{(i) => <Select id={i} value={repeat} onChange={(e) => { setRepeat(e.target.value); setDay("1"); }}><option value="hour">Every hour</option><option value="day">Every day</option><option value="weekday">Weekdays</option><option value="week">Every week</option><option value="month">Every month</option></Select>}</Field>
        <Field label={repeat === "hour" ? "Minute (from the time)" : "Time"}>{(i) => <Input id={i} type="time" required value={time} onChange={(e) => setTime(e.target.value)} />}</Field>
        {repeat === "week" && <Field label="Day">{(i) => <Select id={i} value={day} onChange={(e) => setDay(e.target.value)}>{["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"].map((d, n) => <option key={d} value={n}>{d}</option>)}</Select>}</Field>}
        {repeat === "month" && <Field label="Day of month" hint="1 to 28">{(i) => <Input id={i} type="number" min={1} max={28} value={day} onChange={(e) => setDay(e.target.value)} />}</Field>}
      </div>
      <Checkbox checked={unattended} onChange={setUnattended}><strong>Run without asking me.</strong> <span className="text-muted">This covers the workflow as it is now. If you edit it, you are asked again. Removing files and drafting email always wait for you.</span></Checkbox>
      <p className="text-muted">{describeCron(cron)}, {zone} time.</p>
      <Button type="submit" variant="primary" disabled={add.isPending || !time}>Add schedule</Button>
    </form>
  );
}

export function Schedules() {
  const { go } = useStore();
  const [adding, setAdding] = useState(false);
  const schedules = useGet<Schedule[]>("/schedules").data ?? [];
  const workflows = useGet<WorkflowSummary[]>("/workflows").data ?? [];
  const reminders = useGet<Reminder[]>("/reminders").data ?? [];
  const events = useGet<CalendarEvent[]>("/calendar").data ?? [];
  const patch = useAction(({ id, ...b }: { id: string; enabled?: boolean; unattended?: boolean }) => api.patch(`/schedules/${id}`, b), { refresh: ["/schedules"] });
  const remove = useAction((path: string) => api.del(path), { refresh: ["/schedules", "/reminders", "/calendar"] });
  return (
    <Page title="Schedules" intro="Schedules and reminders work while IntentOS is open, including when its window is closed to the tray." action={workflows.length > 0 && <Button variant={schedules.length ? "default" : "primary"} onClick={() => setAdding(true)}><CalendarPlus />New schedule</Button>}>
      {schedules.length === 0 ? <Empty title="Nothing is scheduled">{workflows.length ? "Pick a workflow and when it should run." : <><p>A schedule runs one of your workflows, so create a workflow first.</p><Button className="mt-4" onClick={() => go("templates")}>See templates</Button></>}</Empty> : (
        <ul className="mb-8 divide-y divide-line border-y border-line">{schedules.map((s) => (
          <li key={s.id} className="py-3">
            <div className="flex items-start gap-4">
              <div className="min-w-0 flex-1"><Switch label={s.workflow_name} checked={s.enabled} onChange={(enabled) => patch.mutate({ id: s.id, enabled })}
                hint={<>{describeCron(s.schedule)}. {s.enabled ? `Next: ${when(s.next_run_at)}. ` : "Off. "}{s.unattended ? "Runs without asking." : "Asks before running."}{s.last_result && s.last_run_at ? ` Last time: ${s.last_result}, ${when(s.last_run_at)}.` : ""}</>} /></div>
              <Button variant="quiet" size="icon" className="mt-2" aria-label={`Delete schedule for ${s.workflow_name}`} onClick={() => remove.mutate(`/schedules/${s.id}`)}><Trash2 /></Button>
            </div>
            {s.needs_reapproval && <Notice action={<Button size="sm" variant="primary" onClick={() => patch.mutate({ id: s.id, unattended: true })}>Allow the new version</Button>}>The workflow changed, so it asks before running.</Notice>}
          </li>))}</ul>)}
      <Section title="Reminders">{reminders.length === 0 ? <p className="text-muted">None. Try “Remind me to call the office tomorrow at 10am”.</p> : <ul>{reminders.map((r) => <li key={r.id} className="flex items-center gap-3 py-1"><span className="min-w-0 flex-1">{r.text}</span><span className={`text-sm ${r.status === "fired" ? "text-amber" : "text-muted"}`}>{r.status === "fired" ? "Due " : ""}{when(r.due_at)}</span><Button variant="quiet" size="icon" aria-label={`Dismiss ${r.text}`} onClick={() => remove.mutate(`/reminders/${r.id}`)}><Trash2 /></Button></li>)}</ul>}</Section>
      <Section title="Calendar" hint="Kept on this computer." action={events.length > 0 && <Button size="sm" onClick={async () => download("intentos.ics", await api.get<string>("/calendar/export.ics"), "text/calendar")}><Download />Export .ics</Button>}>
        {events.length === 0 ? <p className="text-muted">No upcoming events. Try “Schedule a meeting called Review on Friday at 3pm”.</p> : <ul>{events.map((e) => <li key={e.id} className="flex items-center gap-3 py-1"><span className="min-w-0 flex-1">{e.title}</span><span className="text-sm text-muted">{when(e.starts_at)}</span><Button variant="quiet" size="icon" aria-label={`Delete ${e.title}`} onClick={() => remove.mutate(`/calendar/${e.id}`)}><Trash2 /></Button></li>)}</ul>}</Section>
      <Dialog open={adding} onClose={() => setAdding(false)} title="New schedule">{workflows.length > 0 && <NewSchedule workflows={workflows} onClose={() => setAdding(false)} />}</Dialog>
    </Page>
  );
}
