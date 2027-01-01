import type { Integration } from "@intentos/schemas";
import { Button, cn } from "@intentos/ui";
import { Page } from "../components/Page";
import { useGet, useStore, type Screen } from "../lib/store";

const STATE: Record<Integration["state"], [string, string]> = { connected: ["Ready", "text-teal"], available: ["Not set up", "text-muted"], unavailable: ["Missing on this computer", "text-amber"], not_built: ["Not in this version", "text-faint"] };
const ACTION: Record<string, string> = { ai: "AI settings", permissions: "Permissions", schedules: "Schedules" };

export function Integrations() {
  const { go } = useStore();
  const { data } = useGet<Integration[]>("/integrations");
  return (
    <Page title="Integrations" intro="What IntentOS can work with on this computer.">
      <ul className="divide-y divide-line border-y border-line">{data?.map((i) => (
        <li key={i.id} className={cn("grid gap-x-8 gap-y-2 py-4 sm:grid-cols-[minmax(0,1fr)_11rem_9rem] sm:items-center", i.state === "not_built" && "opacity-75")}>
          <div><h2 className="font-display text-lg">{i.name}</h2><p>{i.description}</p><p className="text-sm text-muted">{i.detail}</p></div>
          <span className={cn("text-sm", STATE[i.state][1])}>{STATE[i.state][0]}</span>
          <span>{i.settings && <Button size="sm" onClick={() => go(i.settings as Screen)}>{ACTION[i.settings]}</Button>}</span>
        </li>))}</ul>
    </Page>
  );
}
