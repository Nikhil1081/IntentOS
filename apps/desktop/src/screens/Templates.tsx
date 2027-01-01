import type { Template, Workflow } from "@intentos/schemas";
import { Button } from "@intentos/ui";
import { Page } from "../components/Page";
import { api } from "../lib/api";
import { useAction, useGet, useStore } from "../lib/store";

export function Templates() {
  const { go } = useStore();
  const { data } = useGet<Template[]>("/templates");
  const use = useAction((t: Template) => api.post<Workflow>("/workflows/import", { format: "intentos.workflow/1", name: t.name, description: t.description, graph: t.graph }), { refresh: ["/workflows"], done: "Added to your workflows", then: (w) => go("workflows", w.id) });
  return (
    <Page title="Templates" intro="Ready-made workflows. Adding one makes your own copy to change.">
      <ul className="divide-y divide-line border-y border-line">{data?.map((t) => (
        <li key={t.id} className="grid gap-x-8 gap-y-3 py-5 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] md:items-center">
          <div><h2 className="font-display text-xl">{t.name}</h2><p className="text-muted">{t.description}</p></div>
          <ol aria-label="Steps" className="flex flex-wrap items-center gap-y-1.5 text-sm">{t.graph.nodes.filter((n) => n.kind === "action").map((n, i) => <li key={n.id} className="flex items-center">{i > 0 && <span aria-hidden className="h-0.5 w-3 bg-line" />}<span className={`rounded px-2 py-0.5 ${n.tool === "control.approval" || n.tool === "files.trash" || n.tool === "email.draft" ? "bg-amber/15 text-amber" : "bg-raised"}`}>{n.title}</span></li>)}</ol>
          <Button disabled={use.isPending} onClick={() => use.mutate(t)}>Use template</Button>
        </li>))}</ul>
      <p className="mt-4 text-sm text-muted">Steps in amber wait for your approval.</p>
    </Page>
  );
}
