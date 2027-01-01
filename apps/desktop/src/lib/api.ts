import type { BackendEvent } from "@intentos/schemas";

let base = "/api/v1";
let token = "";

export const inDesktopApp = () => "__TAURI_INTERNALS__" in window;

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

/** Ask the Rust side where the backend is. It waits until the backend has started. */
export async function connect(): Promise<void> {
  if (!inDesktopApp()) return;
  const { invoke } = await import("@tauri-apps/api/core");
  const info = await invoke<{ port: number; token: string }>("backend_info");
  base = `http://127.0.0.1:${info.port}/api/v1`;
  token = info.token;
}

const headers = (extra: Record<string, string> = {}): Record<string, string> => (token ? { authorization: `Bearer ${token}`, ...extra } : extra);

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  let r: Response;
  try {
    r = await fetch(base + path, {
      method,
      headers: headers(body !== undefined && !form ? { "content-type": "application/json" } : {}),
      body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The IntentOS engine is not responding. Restart the app.", 0);
  }
  if (!r.ok) {
    const detail = await r.json().then((j) => j.detail, () => null);
    throw new ApiError(typeof detail === "string" ? detail : Array.isArray(detail) ? (detail[0]?.msg ?? "The request was not valid.") : `Request failed (${r.status}).`, r.status);
  }
  if (r.status === 204) return undefined as T;
  return (r.headers.get("content-type")?.includes("json") ? r.json() : r.text()) as Promise<T>;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body: unknown = undefined) => request<T>("POST", path, body),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  del: (path: string) => request<void>("DELETE", path),
};

/** Split a server-sent-event buffer into complete events and the unfinished rest. */
export function parseEvents(buffer: string): { events: BackendEvent[]; rest: string } {
  const parts = buffer.split("\n\n");
  const rest = parts.pop() ?? "";
  const events = parts.flatMap((p) => {
    const line = p.split("\n").find((l) => l.startsWith("data: "));
    return line ? [JSON.parse(line.slice(6)) as BackendEvent] : [];
  });
  return { events, rest };
}

/** EventSource cannot send an Authorization header, so the stream is read with fetch. Reconnects and replays. */
export function listen(onEvent: (e: BackendEvent) => void, onState: (connected: boolean) => void): () => void {
  const stop = new AbortController();
  let last = 0;
  (async () => {
    while (!stop.signal.aborted) {
      try {
        const r = await fetch(`${base}/events`, { headers: headers(last ? { "last-event-id": String(last) } : {}), signal: stop.signal });
        if (!r.ok || !r.body) throw new Error(String(r.status));
        onState(true);
        const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = "";
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          const parsed = parseEvents(buffer + value);
          buffer = parsed.rest;
          for (const e of parsed.events) { last = e.id; onEvent(e); }
        }
      } catch { /* fall through to reconnect */ }
      if (stop.signal.aborted) return;
      onState(false);
      await new Promise((ok) => setTimeout(ok, 1200));
    }
  })();
  return () => stop.abort();
}
