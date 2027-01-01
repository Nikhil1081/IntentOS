import type { StepStatus, TaskStatus } from "@intentos/schemas";

export const STATUS: Record<TaskStatus, { label: string; tone: "amber" | "teal" | "red" | "muted" }> = {
  CREATED: { label: "Starting", tone: "teal" }, PLANNING: { label: "Planning", tone: "teal" }, AWAITING_APPROVAL: { label: "Needs you", tone: "amber" },
  EXECUTING: { label: "Running", tone: "teal" }, VERIFYING: { label: "Checking", tone: "teal" }, COMPLETED: { label: "Done", tone: "teal" },
  FAILED: { label: "Stopped", tone: "red" }, CANCELLED: { label: "Cancelled", tone: "muted" }, PAUSED: { label: "Paused", tone: "amber" }, RECOVERED: { label: "Recovering", tone: "teal" },
};
export const STEP: Record<StepStatus, string> = {
  PENDING: "Not started", AWAITING_APPROVAL: "Needs you", RUNNING: "Running", VERIFYING: "Checking", SUCCEEDED: "Done", FAILED: "Failed", SKIPPED: "Skipped", CANCELLED: "Stopped",
};
export const TONE = { amber: "text-amber", teal: "text-teal", red: "text-red", muted: "text-muted" };
export const isLive = (s: TaskStatus) => ["CREATED", "PLANNING", "EXECUTING", "VERIFYING", "RECOVERED"].includes(s);

export function bytes(n: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1000 && i < units.length - 1) { n /= 1000; i++; }
  return `${n < 10 && i ? n.toFixed(1) : Math.round(n)} ${units[i]}`;
}
export const when = (iso: string) => new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
export function ago(iso: string, now = Date.now()): string {
  const s = (now - new Date(iso).getTime()) / 1000;
  return s < 60 ? "just now" : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : when(iso);
}
export const fileName = (p: string) => p.split(/[\\/]/).pop() || p;
export const folderOf = (p: string) => p.replace(/[\\/][^\\/]*$/, "");

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
/** Describe the cron patterns the schedule form creates. Anything else is shown as written. */
export function describeCron(cron: string): string {
  const [m, h, dom, mon, dow] = cron.split(" ");
  if (!/^\d+$/.test(m ?? "") || mon !== "*") return cron;
  if (h === "*") return `Every hour at ${m.padStart(2, "0")} minutes past`;
  if (!/^\d+$/.test(h ?? "")) return cron;
  const t = `${h.padStart(2, "0")}:${m.padStart(2, "0")}`;
  if (dom === "*" && dow === "*") return `Every day at ${t}`;
  if (dom === "*" && dow === "1-5") return `Weekdays at ${t}`;
  if (dom === "*" && /^[0-6]$/.test(dow ?? "")) return `Every ${DAYS[Number(dow)]} at ${t}`;
  if (/^\d+$/.test(dom ?? "") && dow === "*") return `Day ${dom} of each month at ${t}`;
  return cron;
}
