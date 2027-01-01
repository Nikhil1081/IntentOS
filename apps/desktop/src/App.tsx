import type { TaskSummary } from "@intentos/schemas";
import { Button, cn, Notice, Tip } from "@intentos/ui";
import { Activity, Blocks, CalendarClock, FileSearch, KeyRound, LayoutTemplate, Octagon, ScrollText, Sparkles, SquareTerminal, Stethoscope, Workflow as WorkflowIcon, X, type LucideIcon } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { lazy, Suspense, useEffect, type ReactNode } from "react";
import { api } from "./lib/api";
import { onSummoned } from "./lib/desktop";
import { useAction, useGet, useSettings, useStore, type Screen } from "./lib/store";
import { AISettings } from "./screens/AISettings";
import { Audit } from "./screens/Audit";
import { Command } from "./screens/Command";
import { Diagnostics } from "./screens/Diagnostics";
import { Documents } from "./screens/Documents";
import { Integrations } from "./screens/Integrations";
import { Onboarding } from "./screens/Onboarding";
import { Permissions } from "./screens/Permissions";
import { Runs } from "./screens/Runs";
import { Schedules } from "./screens/Schedules";
import { Templates } from "./screens/Templates";

const Workflows = lazy(() => import("./screens/Workflows").then((m) => ({ default: m.Workflows })));

const NAV: [Screen, string, LucideIcon][][] = [
  [["command", "Command", SquareTerminal], ["runs", "Timeline", Activity], ["documents", "Documents", FileSearch]],
  [["workflows", "Workflows", WorkflowIcon], ["templates", "Templates", LayoutTemplate], ["schedules", "Schedules", CalendarClock]],
  [["permissions", "Permissions", KeyRound], ["integrations", "Integrations", Blocks], ["audit", "Audit history", ScrollText], ["ai", "AI settings", Sparkles], ["diagnostics", "Diagnostics", Stethoscope]],
];
const VIEW: Record<Screen, () => ReactNode> = {
  command: () => <Command />, runs: () => <Runs />, workflows: () => <Workflows />, templates: () => <Templates />, schedules: () => <Schedules />, documents: () => <Documents />,
  integrations: () => <Integrations />, permissions: () => <Permissions />, audit: () => <Audit />, ai: () => <AISettings />, diagnostics: () => <Diagnostics />,
};

function Rail({ waiting }: { waiting: number }) {
  const { screen, go } = useStore();
  const settings = useSettings();
  const stop = useAction(() => api.post<{ stopped: number }>("/system/stop"), { refresh: ["/settings", "/tasks"], done: "Everything is stopped" });
  return (
    <nav aria-label="Main" className="flex h-full w-16 shrink-0 flex-col overflow-y-auto bg-well py-4 lg:w-56">
      <div className="mb-5 flex items-center gap-2.5 px-4 lg:px-5"><img src="/icon.svg" alt="" className="size-8" /><span className="hidden font-display text-xl font-semibold lg:inline">IntentOS</span></div>
      {NAV.map((group, i) => (
        <ul key={i} className="mb-4 space-y-0.5 px-2 lg:px-3">
          {group.map(([id, label, Icon]) => (
            <li key={id}>
              <button type="button" aria-current={screen === id ? "page" : undefined} aria-label={label} title={label} onClick={() => go(id)}
                className={cn("relative flex h-10 w-full items-center justify-center gap-3 rounded-md px-3 lg:justify-start", screen === id ? "bg-raised text-text" : "text-muted hover:bg-panel hover:text-text")}>
                <Icon className="size-[18px] shrink-0" /><span className="hidden lg:inline">{label}</span>
                {id === "runs" && waiting > 0 && <span className="absolute top-1 right-1 flex h-5 min-w-5 items-center justify-center rounded-full bg-amber px-1 text-xs font-bold text-ink lg:top-2.5 lg:right-3" aria-label={`${waiting} waiting for you`}>{waiting}</span>}
              </button>
            </li>))}
        </ul>))}
      <div className="mt-auto px-2 lg:px-3">
        <Tip text="Stops every task, command and schedule at once">
          <Button variant="danger" className="w-full px-0" disabled={settings?.halted || stop.isPending} onClick={() => stop.mutate()} aria-label="Emergency stop"><Octagon /><span className="hidden lg:inline">Emergency stop</span></Button>
        </Tip>
      </div>
    </nav>
  );
}

export function App() {
  const { screen, go, online, toasts, dismiss } = useStore();
  const settings = useSettings();
  const waiting = useGet<TaskSummary[]>("/tasks?status=AWAITING_APPROVAL").data?.length ?? 0;
  const resume = useAction(() => api.post("/system/resume"), { refresh: ["/settings"], done: "IntentOS is running again" });

  useEffect(() => {
    const focus = () => { go("command"); setTimeout(() => document.getElementById("prompt")?.focus(), 60); };
    const key = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); focus(); } };
    window.addEventListener("keydown", key);
    const off = onSummoned(focus);
    return () => { window.removeEventListener("keydown", key); void off.then((f) => f()); };
  }, [go]);

  const toaster = (
    <div aria-live="polite" className="pointer-events-none fixed right-4 bottom-4 z-50 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2">
      <AnimatePresence>{toasts.map((t) => (
        <motion.div key={t.id} layout initial={{ opacity: 0, x: 24 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }}
          className={cn("pointer-events-auto flex items-start justify-between gap-3 rounded-md border-l-3 bg-raised py-2.5 pr-2 pl-4 shadow-lg", { teal: "border-teal", red: "border-red", amber: "border-amber" }[t.tone])}>
          <span className="min-w-0 break-words">{t.text}</span><button type="button" aria-label="Dismiss" onClick={() => dismiss(t.id)} className="p-1 text-muted hover:text-text"><X className="size-4" /></button>
        </motion.div>))}</AnimatePresence>
    </div>);

  if (settings && !settings.onboarded) return <><Onboarding />{toaster}</>;
  return (
    <div className="flex h-full">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-amber focus:p-2 focus:text-ink">Skip to content</a>
      <Rail waiting={waiting} />
      <div className="flex min-w-0 flex-1 flex-col">
        {!online && <Notice tone="red">Lost contact with the IntentOS engine. Reconnecting…</Notice>}
        {settings?.halted && <Notice tone="red" action={<Button variant="primary" size="sm" onClick={() => resume.mutate()}>Resume IntentOS</Button>}>Emergency stop is active. No task, command or schedule can run.</Notice>}
        {settings?.read_only && !settings.halted && <Notice action={<Button size="sm" onClick={() => go("permissions")}>Permissions</Button>}>Read-only mode is on. IntentOS can look, but cannot change anything.</Notice>}
        <main id="main" tabIndex={-1} className="min-h-0 flex-1 overflow-y-auto outline-none">
          <Suspense fallback={<p className="p-8 text-muted">Opening…</p>}>
            <motion.div key={screen} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.14 }} className="h-full">{VIEW[screen]()}</motion.div>
          </Suspense>
        </main>
      </div>
      {toaster}
    </div>
  );
}
