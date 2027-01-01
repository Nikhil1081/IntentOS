import type { BackendEvent, Settings } from "@intentos/schemas";
import { QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, listen } from "./api";
import { notify } from "./desktop";

export const client = new QueryClient({ defaultOptions: { queries: { retry: 1, staleTime: 2000, refetchOnWindowFocus: false } } });
export const useGet = <T,>(path: string | null, options: { refetchInterval?: number } = {}) =>
  useQuery({ queryKey: [path], queryFn: () => api.get<T>(path as string), enabled: path !== null, ...options });

export type Screen = "command" | "runs" | "workflows" | "templates" | "schedules" | "documents" | "integrations" | "permissions" | "audit" | "ai" | "diagnostics";
const SCREENS: Screen[] = ["command", "runs", "workflows", "templates", "schedules", "documents", "integrations", "permissions", "audit", "ai", "diagnostics"];

interface Live { text: string; output: string; done?: number; total?: number }
interface Toast { id: number; text: string; tone: "teal" | "red" | "amber" }
interface Store {
  screen: Screen; param: string | null; go: (s: Screen, param?: string | null) => void;
  live: Record<string, Live>; online: boolean; toasts: Toast[]; toast: (text: string, tone?: Toast["tone"]) => void; dismiss: (id: number) => void;
}
const Context = createContext<Store | null>(null);
export function useStore(): Store {
  const s = useContext(Context);
  if (!s) throw new Error("useStore outside StoreProvider");
  return s;
}

const readHash = (): [Screen, string | null] => {
  const [s, p] = window.location.hash.slice(2).split("/");
  return [SCREENS.includes(s as Screen) ? (s as Screen) : "command", p || null];
};

export function StoreProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [[screen, param], setRoute] = useState(readHash);
  const [live, setLive] = useState<Record<string, Live>>({});
  const [online, setOnline] = useState(true);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(1);

  const go = useCallback((s: Screen, p: string | null = null) => { window.location.hash = `/${s}${p ? `/${p}` : ""}`; }, []);
  const dismiss = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const toast = useCallback((text: string, tone: Toast["tone"] = "teal") => {
    const id = next.current++;
    setToasts((t) => [...t.slice(-3), { id, text, tone }]);
    setTimeout(() => dismiss(id), tone === "red" ? 9000 : 4500);
  }, [dismiss]);

  useEffect(() => {
    const f = () => setRoute(readHash());
    window.addEventListener("hashchange", f);
    return () => window.removeEventListener("hashchange", f);
  }, []);

  useEffect(() => {
    const refresh = (...paths: string[]) => qc.invalidateQueries({ predicate: (q) => paths.some((p) => String(q.queryKey[0] ?? "").startsWith(p)) });
    const onEvent = (e: BackendEvent) => {
      const key = `${e.task_id}.${e.step}`;
      if (e.type === "step.token" || e.type === "step.output")
        setLive((l) => { const c = l[key] ?? { text: "", output: "" }; return { ...l, [key]: e.type === "step.token" ? { ...c, text: c.text + e.text } : { ...c, output: (c.output + e.text).slice(-8000) } }; });
      else if (e.type === "step.progress") setLive((l) => ({ ...l, [key]: { ...(l[key] ?? { text: "", output: "" }), done: e.done, total: e.total } }));
      else if (e.type === "task.updated") {
        refresh("/tasks", "/workflows");
        if (["COMPLETED", "FAILED", "CANCELLED"].includes(e.status ?? "")) {
          refresh("/documents", "/reminders", "/calendar", "/notes", "/audit", "/schedules");
          setLive((l) => Object.fromEntries(Object.entries(l).filter(([k]) => !k.startsWith(`${e.task_id}.`))));
        }
        if (e.status === "AWAITING_APPROVAL" && document.hidden) void notify("IntentOS needs you", "A task is waiting for your approval.");
      } else if (e.type === "step.updated") refresh("/tasks");
      else if (e.type === "permissions.updated") refresh("/permissions", "/documents", "/integrations");
      else if (e.type === "settings.updated" || e.type === "system.halted") refresh("/settings", "/integrations");
      else if (e.type === "reminder.due") { void notify("Reminder", e.text ?? ""); toast(`Reminder: ${e.text}`, "amber"); refresh("/reminders"); }
    };
    return listen(onEvent, (up) => { setOnline(up); if (up) void qc.invalidateQueries(); });
  }, [qc, toast]);

  const value = useMemo(() => ({ screen, param, go, live, online, toasts, toast, dismiss }), [screen, param, go, live, online, toasts, toast, dismiss]);
  return <Context value={value}>{children}</Context>;
}

/** Run a change, refresh what it affects, and report failures in a toast. */
export function useAction<A = void, R = unknown>(fn: (arg: A) => Promise<R>, options: { refresh?: string[]; done?: string; then?: (r: R) => void } = {}) {
  const qc = useQueryClient();
  const { toast } = useStore();
  return useMutation({
    mutationFn: fn,
    onSuccess: (r) => {
      for (const p of options.refresh ?? []) void qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0] ?? "").startsWith(p) });
      if (options.done) toast(options.done);
      options.then?.(r);
    },
    onError: (e) => toast(e.message, "red"),
  });
}

export const useSettings = () => useGet<Settings>("/settings").data;
export const useSaveSettings = (done?: string) => useAction((s: Partial<Settings>) => api.patch<Settings>("/settings", s), { refresh: ["/settings", "/integrations"], done });
