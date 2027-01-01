/** Native features. Each has a plain fallback so the interface also works in a browser during development. */
import { inDesktopApp } from "./api";

export async function pickFolder(): Promise<string | null> {
  if (!inDesktopApp()) return window.prompt("Full path of the folder");
  const { open } = await import("@tauri-apps/plugin-dialog");
  return (await open({ directory: true })) as string | null;
}

export async function pickFiles(multiple = true): Promise<string[]> {
  if (!inDesktopApp()) return (window.prompt("Full paths of the files, separated by ;") ?? "").split(";").map((s) => s.trim()).filter(Boolean);
  const { open } = await import("@tauri-apps/plugin-dialog");
  const r = await open({ multiple });
  return r === null ? [] : Array.isArray(r) ? r : [r];
}

export async function notify(title: string, body: string): Promise<void> {
  if (inDesktopApp()) {
    const n = await import("@tauri-apps/plugin-notification");
    if ((await n.isPermissionGranted()) || (await n.requestPermission()) === "granted") n.sendNotification({ title, body });
  } else if ("Notification" in window && Notification.permission === "granted") new Notification(title, { body });
}

export async function onFilesDropped(handler: (paths: string[]) => void): Promise<() => void> {
  if (!inDesktopApp()) return () => {};
  const { getCurrentWebview } = await import("@tauri-apps/api/webview");
  return getCurrentWebview().onDragDropEvent((e) => { if (e.payload.type === "drop") handler(e.payload.paths); });
}

export async function onSummoned(handler: () => void): Promise<() => void> {
  if (!inDesktopApp()) return () => {};
  const { listen } = await import("@tauri-apps/api/event");
  return listen("summoned", handler);
}

export function download(name: string, content: string, type = "application/json"): void {
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([content], { type })), download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
