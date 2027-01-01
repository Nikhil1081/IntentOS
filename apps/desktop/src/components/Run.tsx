import type { Change, MissingGrant, Step, Task } from "@intentos/schemas";
import { Button, Checkbox, cn, Notice } from "@intentos/ui";
import { ArrowRight, Check, CornerDownRight, Minus, Pause, Play, RotateCcw, Square, Undo2, X } from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";
import { api } from "../lib/api";
import { ago, fileName, isLive, STATUS, STEP, TONE } from "../lib/format";
import { useAction, useGet, useStore } from "../lib/store";
import { Markdown } from "./Markdown";
import { More, Output } from "./Output";

const VERB: Record<Change["op"], string> = { move: "Move", copy: "Copy", create: "Create", trash: "Remove", open: "Open", run: "Run", draft: "To", schedule: "When" };

function ChangeLine({ c }: { c: Change }) {
  if ((c.op === "move" || c.op === "copy") && c.target && c.source) {
    const renamed = fileName(c.source) !== fileName(c.target);
    return (
      <div className="grid gap-x-3 sm:grid-cols-[minmax(0,1fr)_1rem_minmax(0,1fr)] sm:items-baseline">
        <span className="break-words">{fileName(c.source)}</span>
        <ArrowRight className="hidden size-4 translate-y-0.5 text-faint sm:block" aria-label="to" />
        <span className="break-words text-muted">{c.detail || c.target.replace(/[\\/][^\\/]*$/, "")}{renamed && <span className="text-amber"> as {fileName(c.target)}</span>}</span>
      </div>);
  }
  return <p className="break-words"><span className="text-muted">{VERB[c.op]} </span>{c.source ?? ""}{c.target ? `${c.source ? " in " : ""}${c.target}` : ""}{c.detail ? <span className="text-muted">{c.source || c.target ? ", " : ""}{c.detail}</span> : null}</p>;
}

function Node({ status }: { status: Step["status"] }) {
  const base = "relative z-10 flex size-6 items-center justify-center rounded-full [&_svg]:size-3.5";
  if (status === "SUCCEEDED") return <motion.span initial={{ scale: 0.5 }} animate={{ scale: 1 }} className={cn(base, "bg-teal text-ink")}><Check strokeWidth={3.5} /></motion.span>;
  if (status === "FAILED") return <span className={cn(base, "bg-red text-ink")}><X strokeWidth={3.5} /></span>;
  if (status === "AWAITING_APPROVAL") return <span className={cn(base, "bg-amber")} />;
  if (status === "RUNNING" || status === "VERIFYING") return <span className={cn(base, "bg-bg ring-3 ring-teal ring-inset")} />;
  if (status === "SKIPPED" || status === "CANCELLED") return <span className={cn(base, "bg-raised text-muted")}><Minus strokeWidth={3} /></span>;
  return <span className={cn(base, "bg-bg ring-2 ring-faint ring-inset")} />;
}

function StepRow({ step, task, last }: { step: Step; task: Task; last: boolean }) {
  const { live } = useStore();
  const l = live[`${task.id}.${step.step_key}`];
  const active = step.status === "RUNNING" || step.status === "VERIFYING";
  const waiting = task.status === "AWAITING_APPROVAL" && ["PENDING", "AWAITING_APPROVAL"].includes(step.status);
  const changes = step.preview?.changes ?? [];
  const tone = step.status === "FAILED" ? "text-red" : step.status === "AWAITING_APPROVAL" ? "text-amber" : active || step.status === "SUCCEEDED" ? "text-teal" : "text-muted";
  return (
    <li className="relative grid grid-cols-[1.5rem_minmax(0,1fr)] gap-x-4 pb-7" data-status={step.status}>
      {!last && <span aria-hidden className={cn("absolute top-6 bottom-0 left-[11px] w-0.5", active ? "run-flow" : step.status === "SUCCEEDED" ? "bg-teal" : "bg-line")} />}
      <Node status={step.status} />
      <div className="min-w-0 space-y-2">
        <div className="flex items-baseline justify-between gap-4">
          <h3 className="font-sans font-bold">{step.title}</h3>
          <span className={cn("shrink-0 text-sm", tone)}>{STEP[step.status]}{step.attempts > 1 && `, attempt ${step.attempts}`}</span>
        </div>
        {waiting && step.preview && step.preview.summary !== step.title && <p>{step.preview.summary}</p>}
        {waiting && !step.preview && step.policy?.effect === "allow" && step.policy.reason.startsWith("Checked when") && <p className="text-sm text-muted">{step.policy.reason}</p>}
        {(waiting || (step.status === "SUCCEEDED" && step.tool_name.startsWith("files."))) && changes.length > 0 && !["files.create_folder", "files.archive"].includes(step.tool_name) &&
          <More items={changes} show={waiting ? 8 : 3}>{(c) => <ChangeLine c={c} />}</More>}
        {active && l?.total ? (
          <div className="flex items-center gap-3 text-sm text-muted tabular-nums"><progress className="h-1.5 w-full max-w-sm appearance-none overflow-hidden rounded-full bg-raised [&::-webkit-progress-bar]:bg-raised [&::-webkit-progress-value]:bg-teal" value={l.done} max={l.total} />{l.done} of {l.total}</div>) : null}
        {active && l?.text && <Markdown text={l.text} />}
        {active && l?.output && <pre className="max-h-60 overflow-auto rounded bg-well p-3 text-sm whitespace-pre-wrap">{l.output}</pre>}
        {step.error && <p className="text-red">{step.error}</p>}
        {step.status === "SUCCEEDED" && <Output step={step} />}
        {step.verification && step.status === "SUCCEEDED" && (
          <details className="text-sm"><summary className="text-muted hover:text-text">{step.verification.checks.length} {step.verification.checks.length === 1 ? "check" : "checks"} passed</summary>
            <ul className="mt-1 space-y-0.5">{step.verification.checks.map((c) => <li key={c.name} className="flex gap-2"><Check className="mt-1 size-3.5 shrink-0 text-teal" />{c.name}{c.detail && <span className="text-muted">({c.detail})</span>}</li>)}</ul></details>)}
      </div>
    </li>
  );
}

const GRANT_LABEL: Record<string, string> = { read: "Allow reading", write: "Allow changes in", delete: "Allow removing from", open: "Allow opening", run: "Allow running", navigate: "Allow visiting", use: "Allow" };

function Decision({ task }: { task: Task }) {
  const a = task.approval!;
  const [checked, setChecked] = useState<string[]>([]);
  const approve = useAction(() => api.post(`/tasks/${task.id}/approve`, { hash: a.hash, confirmed_steps: checked }), { refresh: ["/tasks"] });
  const reject = useAction(() => api.post(`/tasks/${task.id}/cancel`), { refresh: ["/tasks"] });
  const grant = useAction(async (m: MissingGrant) => { await api.post("/permissions", m); await api.post(`/tasks/${task.id}/refresh`); }, { refresh: ["/tasks", "/permissions"], done: "Access granted" });
  const missing = a.blocked.flatMap((b) => b.missing).filter((m, i, all) => all.findIndex((x) => JSON.stringify(x) === JSON.stringify(m)) === i);
  const steps = new Map(task.steps.map((s) => [s.step_key, s]));
  return (
    <div className="sticky bottom-0 z-20 -mx-2 rounded-t-lg border-t-2 border-amber bg-panel px-5 py-4 shadow-[0_-12px_24px_-12px_rgb(0_0_0/0.5)]">
      {a.blocked.length > 0 ? (
        <div className="space-y-3">
          <p className="font-display text-lg">{missing.length ? "This needs your permission first" : "IntentOS cannot do this"}</p>
          {a.blocked.map((b) => <p key={b.step} className="text-muted">{steps.get(b.step)?.title}: {b.reason}</p>)}
          <div className="flex flex-wrap gap-2">
            {missing.map((m) => <Button key={m.resource + m.capability} variant="primary" disabled={grant.isPending} onClick={() => grant.mutate(m)} title={m.resource}>{GRANT_LABEL[m.capability]} {m.resource_type === "clipboard" ? "the clipboard" : fileName(m.resource)}</Button>)}
            <Button variant="quiet" onClick={() => reject.mutate()}>Cancel task</Button>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          {a.confirm.map((k) => (
            <Checkbox key={k} checked={checked.includes(k)} onChange={(v) => setChecked((c) => (v ? [...c, k] : c.filter((x) => x !== k)))}>
              <strong>{steps.get(k)?.preview?.summary ?? steps.get(k)?.title}.</strong> <span className="text-muted">{steps.get(k)?.policy?.reason}</span>
            </Checkbox>))}
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary" disabled={approve.isPending || a.confirm.some((k) => !checked.includes(k))} onClick={() => approve.mutate()}><Play />{a.step ? "Approve and continue" : "Approve and run"}</Button>
            <Button variant="quiet" onClick={() => reject.mutate()}>Cancel task</Button>
          </div>
        </div>
      )}
    </div>
  );
}

export function Run({ id, heading = true }: { id: string; heading?: boolean }) {
  const q = useGet<Task>(`/tasks/${id}`);
  const act = useAction((a: string) => api.post<{ restored?: number; problems?: string[] }>(`/tasks/${id}/${a}`), { refresh: ["/tasks", "/documents"] });
  const { toast, go } = useStore();
  const t = q.data;
  if (q.error) return <Notice tone="red">{q.error.message}</Notice>;
  if (!t) return <p className="text-muted">Loading the task…</p>;
  const s = STATUS[t.status];
  const undo = () => act.mutate("undo", { onSuccess: (r) => { toast(`${r.restored} change${r.restored === 1 ? "" : "s"} undone`, r.problems?.length ? "amber" : "teal"); for (const p of r.problems ?? []) toast(`Not undone: ${p}`, "red"); } });
  return (
    <article aria-label={t.prompt}>
      {heading && <h2 className="font-display text-2xl break-words">{t.prompt}</h2>}
      <p className="mt-1 mb-6 text-muted" role="status"><strong className={TONE[s.tone]}>{s.label}</strong>{t.status === "COMPLETED" && t.summary ? `. ${t.summary}` : `, ${ago(t.updated_at)}`}</p>
      {t.status === "AWAITING_APPROVAL" && (t.plan?.assumptions.length ?? 0) > 0 && (
        <div className="mb-6 space-y-1">{t.plan!.assumptions.map((a) => <p key={a} className="flex gap-2"><CornerDownRight className="mt-1 size-4 shrink-0 text-amber" />{a}</p>)}</div>)}
      {t.error && <div className="mb-6"><Notice tone={t.status === "FAILED" && t.error_code !== "needs_clarification" && t.error_code !== "nothing_to_do" ? "red" : "amber"}
        action={t.error_code === "needs_clarification" && /AI settings/.test(t.error) ? <Button size="sm" onClick={() => go("ai")}>AI settings</Button> : /Permissions/.test(t.error) ? <Button size="sm" onClick={() => go("permissions")}>Permissions</Button> : undefined}>{t.error}</Notice></div>}
      <ol>{t.steps.map((x, i) => <StepRow key={x.step_key} step={x} task={t} last={i === t.steps.length - 1} />)}</ol>
      {t.approval && <Decision key={t.approval.hash} task={t} />}
      <div className="flex flex-wrap gap-2">
        {isLive(t.status) && <Button onClick={() => act.mutate("cancel")}><Square />Cancel</Button>}
        {t.status === "EXECUTING" && t.steps.length > 1 && <Button variant="quiet" onClick={() => act.mutate("pause")}><Pause />Pause after this step</Button>}
        {t.status === "PAUSED" && <><Button variant="primary" onClick={() => act.mutate("resume")}><Play />Resume</Button><Button onClick={() => act.mutate("cancel")}><Square />Cancel</Button></>}
        {(t.status === "FAILED" || t.status === "CANCELLED") && t.steps.length > 0 && <Button onClick={() => act.mutate("retry")}><RotateCcw />Retry unfinished steps</Button>}
        {t.can_undo && !isLive(t.status) && t.status !== "AWAITING_APPROVAL" && <Button onClick={undo}><Undo2 />Undo file changes</Button>}
      </div>
    </article>
  );
}
