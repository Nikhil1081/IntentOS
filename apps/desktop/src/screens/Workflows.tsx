import type { Graph, GraphNode, GraphVariable, Task, ToolInfo, Workflow, WorkflowSummary } from "@intentos/schemas";
import { Button, cn, Dialog, Empty, Field, Input, Select, Textarea, Tip } from "@intentos/ui";
import { addEdge, Background, Controls, Handle, Position, ReactFlow, ReactFlowProvider, useNodesInitialized, useReactFlow, type Connection, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { ArrowLeft, Copy, Download, GitBranch, Hand, History, Play, Plus, Save, Trash2, Upload, Zap } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Page } from "../components/Page";
import { api } from "../lib/api";
import { download } from "../lib/desktop";
import { ago, STATUS, TONE } from "../lib/format";
import { choices, fieldKind, newId, parseField, references, showField, upstream, wouldLoop } from "../lib/graph";
import { useAction, useGet, useStore } from "../lib/store";

type Data = { node: GraphNode; problem?: boolean };
type FlowNode = Node<Data, "step">;

function StepNode({ data, selected }: NodeProps<FlowNode>) {
  const { node } = data;
  const trigger = node.kind === "trigger", condition = node.tool === "control.condition", approval = node.tool === "control.approval";
  return (
    <div className={cn("w-48 rounded-md bg-raised px-3 py-2.5 ring-1 ring-line", trigger && "bg-panel", approval && "border-l-3 border-amber", selected && "ring-2 ring-amber")}>
      {!trigger && <Handle type="target" position={Position.Left} />}
      <p className="flex items-center gap-2 leading-tight font-bold">{trigger ? <Zap className="size-4 text-teal" /> : condition ? <GitBranch className="size-4 text-muted" /> : approval ? <Hand className="size-4 text-amber" /> : null}<span className="min-w-0 truncate">{node.title}</span></p>
      {!trigger && <p className="truncate text-sm text-muted">{node.tool}</p>}
      {condition ? <>
        <Handle id="yes" type="source" position={Position.Right} style={{ top: "30%" }} /><Handle id="no" type="source" position={Position.Right} style={{ top: "75%" }} />
        <span className="absolute top-[18%] -right-9 text-xs text-muted">Yes</span><span className="absolute top-[64%] -right-8 text-xs text-muted">No</span>
      </> : <Handle type="source" position={Position.Right} />}
    </div>
  );
}
const NODE_TYPES = { step: StepNode };

const toFlow = (g: Graph): { nodes: FlowNode[]; edges: Edge[] } => ({
  nodes: g.nodes.map((n) => ({ id: n.id, type: "step" as const, position: n.position, data: { node: n } })),
  edges: g.edges.map((e) => ({ id: `${e.source}-${e.branch}-${e.target}`, source: e.source, target: e.target, sourceHandle: e.branch === null ? null : e.branch ? "yes" : "no" })),
});
const toGraph = (nodes: FlowNode[], edges: Edge[], variables: GraphVariable[]): Graph => ({
  nodes: nodes.map((n) => ({ ...n.data.node, position: { x: Math.round(n.position.x), y: Math.round(n.position.y) } })),
  edges: edges.map((e) => ({ source: e.source, target: e.target, branch: e.sourceHandle === "yes" ? true : e.sourceHandle === "no" ? false : null })),
  variables,
});

function ArgField({ name, tool, node, refs, set }: { name: string; tool: ToolInfo; node: GraphNode; refs: { value: string; label: string }[]; set: (v: unknown) => void }) {
  const schema = tool.input_schema.properties![name];
  const kind = fieldKind(name, schema);
  const [raw, setRaw] = useState(showField(node.args[name]));
  const change = (v: string) => { setRaw(v); set(parseField(kind, v)); };
  const required = tool.input_schema.required?.includes(name);
  const label = name.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
  return (
    <div>
      <Field label={required ? label : `${label} (optional)`} hint={schema.description ?? (kind === "list" ? "One per line" : undefined)}>
        {(id) => kind === "choice" ? <Select id={id} value={raw} onChange={(e) => change(e.target.value)}><option value="">{schema.default ? `Default: ${schema.default}` : "Choose"}</option>{choices(schema).map((c) => <option key={c} value={c}>{c.replaceAll("_", " ")}</option>)}</Select>
          : kind === "boolean" ? <Select id={id} value={raw} onChange={(e) => { setRaw(e.target.value); set(e.target.value === "" ? undefined : e.target.value === "true"); }}><option value="">Default: {schema.default ? "yes" : "no"}</option><option value="true">Yes</option><option value="false">No</option></Select>
          : kind === "long" || kind === "list" ? <Textarea id={id} rows={kind === "long" ? 4 : 2} value={raw} onChange={(e) => change(e.target.value)} />
          : <Input id={id} value={raw} placeholder={showField(schema.default)} onChange={(e) => change(e.target.value)} />}
      </Field>
      {refs.length > 0 && kind !== "choice" && kind !== "boolean" && (
        <Select aria-label={`Insert an earlier result into ${label}`} value="" className="mt-1.5 h-8 text-sm text-muted" onChange={(e) => e.target.value && change(kind === "text" && raw ? raw + e.target.value : kind === "long" ? raw + e.target.value : e.target.value)}>
          <option value="">Use an input or earlier result</option>{refs.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
        </Select>)}
    </div>
  );
}

function Editor({ id }: { id: string }) {
  const { go, toast } = useStore();
  const isNew = id === "new";
  const { data: saved } = useGet<Workflow>(isNew ? null : `/workflows/${id}`);
  const { data: tools } = useGet<ToolInfo[]>("/tools");
  const [nodes, setNodes] = useState<FlowNode[]>([]);
  const [edges, setEdges] = useState<Edge[]>([]);
  const [vars, setVars] = useState<GraphVariable[]>([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [dirty, setDirty] = useState(isNew);
  const [selected, setSelected] = useState<string | null>(null);
  const [panel, setPanel] = useState<"none" | "versions" | "run">("none");
  const [adding, setAdding] = useState(false);
  const loaded = useRef("");
  const { fitView } = useReactFlow();
  const measured = useNodesInitialized();
  const count = nodes.length;
  useEffect(() => { if (measured && count) void fitView({ padding: 0.2, maxZoom: 1 }); }, [measured, count, fitView]);

  const load = useCallback((g: Graph) => { const f = toFlow(g); setNodes(f.nodes); setEdges(f.edges); setVars(g.variables); }, []);
  useEffect(() => {
    if (isNew && !loaded.current) { loaded.current = "new"; load({ nodes: [{ id: "start", kind: "trigger", title: "When run", args: {}, position: { x: 0, y: 100 } }], edges: [], variables: [] }); setName("New workflow"); }
    else if (saved && loaded.current !== saved.id) { loaded.current = saved.id; load(saved.graph); setName(saved.name); setDescription(saved.description); setDirty(false); }
  }, [saved, isNew, load]);

  const graph = useMemo(() => toGraph(nodes, edges, vars), [nodes, edges, vars]);
  const save = useAction(() => { const body = { name, description, graph }; return isNew ? api.post<Workflow>("/workflows", body) : api.put<Workflow>(`/workflows/${id}`, body); },
    { refresh: ["/workflows", "/schedules"], done: "Workflow saved", then: (w) => { setDirty(false); loaded.current = w.id; if (isNew) go("workflows", w.id); } });
  const run = useAction((params: Record<string, unknown>) => api.post<Task>(`/workflows/${id}/run`, { params }), { refresh: ["/tasks"], then: (t) => go("runs", t.id) });
  const remove = useAction(() => api.del(`/workflows/${id}`), { refresh: ["/workflows", "/schedules"], done: "Workflow deleted", then: () => go("workflows") });
  const restore = useAction((v: number) => api.get<{ graph: Graph }>(`/workflows/${id}/versions/${v}`), { then: (v) => { load(v.graph); setDirty(true); setPanel("none"); toast("Earlier version loaded. Save to keep it.", "amber"); } });

  const connect = (c: Connection) => {
    if (wouldLoop(graph, c.source, c.target)) return toast("That connection would make a loop.", "red");
    setEdges((es) => addEdge({ ...c, id: `${c.source}-${c.sourceHandle}-${c.target}` }, es)); setDirty(true);
  };
  const add = (t: ToolInfo) => {
    const from = nodes.find((n) => n.id === selected) ?? nodes.reduce<FlowNode | undefined>((a, b) => (!a || b.position.x > a.position.x ? b : a), undefined);
    const nid = newId(t.name, nodes.map((n) => n.id));
    const siblings = from ? edges.filter((e) => e.source === from.id).length : 0;
    const node: GraphNode = { id: nid, kind: "action", tool: t.name, title: t.title, args: {}, position: { x: (from?.position.x ?? 0) + 270, y: (from?.position.y ?? 100) + siblings * 110 } };
    setNodes((ns) => [...ns.map((n) => ({ ...n, selected: false })), { id: nid, type: "step", position: node.position, data: { node }, selected: true }]);
    if (from) setEdges((es) => [...es, { id: `${from.id}-${siblings}-${nid}`, source: from.id, target: nid, sourceHandle: from.data.node.tool === "control.condition" ? (siblings ? "no" : "yes") : null }]);
    setSelected(nid); setAdding(false); setDirty(true);
  };
  const edit = (nid: string, change: Partial<GraphNode>) => { setNodes((ns) => ns.map((n) => (n.id === nid ? { ...n, data: { node: { ...n.data.node, ...change } } } : n))); setDirty(true); };
  const current = nodes.find((n) => n.id === selected)?.data.node;
  const tool = tools?.find((t) => t.name === current?.tool);
  const refs = current && tools ? references(graph, current.id, tools) : [];

  return (
    <div className="flex h-full flex-col">
      <header className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-3">
        <Button variant="quiet" size="icon" aria-label="All workflows" onClick={() => go("workflows")}><ArrowLeft /></Button>
        <h1 className="sr-only">Edit workflow</h1>
        <input aria-label="Workflow name" value={name} maxLength={100} onChange={(e) => { setName(e.target.value); setDirty(true); }} className="min-w-32 flex-1 rounded bg-transparent px-2 py-1 font-display text-xl font-semibold hover:bg-panel focus:bg-well" />
        {saved && <span className="text-sm text-muted">Version {saved.version}{dirty ? ", edited" : ""}</span>}
        {saved && <>
          <Tip text="Version history"><Button variant="quiet" size="icon" aria-label="Version history" onClick={() => setPanel("versions")}><History /></Button></Tip>
          <Tip text="Export as a file"><Button variant="quiet" size="icon" aria-label="Export" onClick={async () => download(`${name}.intentos.json`, JSON.stringify(await api.get(`/workflows/${id}/export`), null, 2))}><Download /></Button></Tip>
          <Tip text="Delete workflow"><Button variant="quiet" size="icon" aria-label="Delete workflow" onClick={() => window.confirm(`Delete “${saved.name}” and its schedules?`) && remove.mutate()}><Trash2 /></Button></Tip></>}
        <Button disabled={!dirty || !name.trim() || save.isPending} variant={dirty ? "primary" : "default"} onClick={() => save.mutate()}><Save />Save</Button>
        {saved && <Button disabled={dirty || run.isPending} title={dirty ? "Save first" : undefined} variant={dirty ? "default" : "primary"} onClick={() => (vars.length ? setPanel("run") : run.mutate({}))}><Play />Run</Button>}
      </header>
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
        <div className="relative min-h-72 flex-1 bg-well">
          <ReactFlow<FlowNode> nodes={nodes} edges={edges} nodeTypes={NODE_TYPES} className="dark" fitView fitViewOptions={{ padding: 0.25, maxZoom: 1 }} deleteKeyCode={["Delete", "Backspace"]}
            onNodesChange={(c) => { setNodes((n) => c.applyTo(n)); if (c.toArray().some((x) => x.type === "remove" || (x.type === "position" && x.dragging))) setDirty(true); }}
            onEdgesChange={(c) => { setEdges((e) => c.applyTo(e)); if (c.toArray().some((x) => x.type === "remove")) setDirty(true); }}
            onConnect={connect} onSelectionChange={({ nodes: s }) => setSelected(s[0]?.id ?? null)}>
            <Background gap={22} color="#33393d" /><Controls showInteractive={false} />
          </ReactFlow>
          <Button variant="default" className="absolute top-3 left-3" onClick={() => setAdding(true)}><Plus />Add a step</Button>
        </div>
        <aside aria-label="Details" className="max-h-[45vh] w-full shrink-0 space-y-5 overflow-y-auto border-line bg-panel p-5 max-lg:border-t lg:max-h-none lg:w-80 lg:border-l">
          {current && current.kind === "action" && tool ? (
            <div key={current.id} className="space-y-5">
              <Field label="Step name" hint={tool.description}>{(i) => <Input id={i} value={current.title} onChange={(e) => edit(current.id, { title: e.target.value })} />}</Field>
              {Object.keys(tool.input_schema.properties ?? {}).map((f) => <ArgField key={f} name={f} tool={tool} node={current} refs={refs}
                set={(v) => { const args = { ...current.args }; if (v === undefined) delete args[f]; else args[f] = v; edit(current.id, { args }); }} />)}
              {upstream(graph, current.id).length === 0 && !edges.some((e) => e.target === current.id) && <p className="text-sm text-amber">Nothing leads to this step, so it runs at the start.</p>}
              <Button variant="danger" size="sm" onClick={() => { setNodes((n) => n.filter((x) => x.id !== current.id)); setEdges((e) => e.filter((x) => x.source !== current.id && x.target !== current.id)); setSelected(null); setDirty(true); }}><Trash2 />Delete step</Button>
            </div>
          ) : (
            <>
              <Field label="Description">{(i) => <Textarea id={i} value={description} onChange={(e) => { setDescription(e.target.value); setDirty(true); }} />}</Field>
              <div><p className="font-bold">Inputs</p><p className="mb-3 text-sm text-muted">Values you can change each time you run this.</p>
                {vars.map((v, i) => (
                  <div key={i} className="mb-3 grid grid-cols-[1fr_1fr_auto] gap-1.5">
                    <Input aria-label="Input name" placeholder="name" value={v.name} onChange={(e) => { setVars(vars.map((x, j) => (j === i ? { ...x, name: e.target.value.replace(/\W/g, "_") } : x))); setDirty(true); }} />
                    <Input aria-label="Default value" placeholder="default" value={showField(v.default)} onChange={(e) => { setVars(vars.map((x, j) => (j === i ? { ...x, default: e.target.value } : x))); setDirty(true); }} />
                    <Button variant="quiet" size="icon" aria-label={`Delete input ${v.name}`} onClick={() => { setVars(vars.filter((_, j) => j !== i)); setDirty(true); }}><Trash2 /></Button>
                  </div>))}
                <Button size="sm" onClick={() => { setVars([...vars, { name: `input${vars.length + 1}`, label: "", default: "" }]); setDirty(true); }}><Plus />Add an input</Button></div>
              <p className="text-sm text-muted">Select a step to edit it. Drag between the dots to connect steps.</p>
            </>)}
        </aside>
      </div>
      <Dialog open={adding} onClose={() => setAdding(false)} title="Add a step" wide>
        <div className="space-y-5">{Object.entries(Object.groupBy(tools ?? [], (t) => t.name.split(".")[0])).map(([g, list]) => (
          <div key={g}><h3 className="mb-1 font-display text-muted capitalize">{g === "dev" ? "Commands" : g === "control" ? "Logic" : g}</h3>
            <ul className="grid gap-x-4 sm:grid-cols-2">{list!.map((t) => <li key={t.name}><button type="button" onClick={() => add(t)} className="h-full w-full rounded px-3 py-2 text-left hover:bg-raised"><strong>{t.title}</strong><span className="block text-sm text-muted">{t.description}</span></button></li>)}</ul></div>))}</div>
      </Dialog>
      <Dialog open={panel === "versions"} onClose={() => setPanel("none")} title="Version history">
        <ul className="divide-y divide-line">{saved?.versions.map((v) => <li key={v.version} className="flex items-center justify-between py-2"><span>Version {v.version}<span className="text-muted">, {ago(v.created_at)}</span></span><Button size="sm" onClick={() => restore.mutate(v.version)}>Load</Button></li>)}</ul>
      </Dialog>
      <Dialog open={panel === "run"} onClose={() => setPanel("none")} title={`Run ${name}`}>
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); run.mutate(Object.fromEntries(vars.map((v) => { const raw = String(f.get(v.name) ?? ""); return [v.name, typeof v.default === "number" && raw !== "" ? Number(raw) : raw]; }))); }}>
          {vars.map((v) => <Field key={v.name} label={v.label || v.name}>{(i) => <Input id={i} name={v.name} defaultValue={showField(v.default)} />}</Field>)}
          <Button type="submit" variant="primary" disabled={run.isPending}><Play />Run</Button>
        </form>
      </Dialog>
    </div>
  );
}

export function Workflows() {
  const { param, go, toast } = useStore();
  const { data } = useGet<WorkflowSummary[]>("/workflows");
  const file = useRef<HTMLInputElement>(null);
  const imported = useAction((w: unknown) => api.post<Workflow>("/workflows/import", w), { refresh: ["/workflows"], done: "Workflow imported. Check its steps before you run it.", then: (w) => go("workflows", w.id) });
  const copy = useAction(async (id: string) => api.post<Workflow>("/workflows/import", await api.get(`/workflows/${id}/export`)), { refresh: ["/workflows"], done: "Workflow copied" });
  if (param) return <ReactFlowProvider key={param}><Editor id={param} /></ReactFlowProvider>;
  return (
    <Page title="Workflows" intro="Steps you have saved, to run again or on a schedule." action={<div className="flex gap-2">
      <input ref={file} type="file" accept=".json,application/json" className="hidden" aria-label="Workflow file" onChange={async (e) => { const f = e.target.files?.[0]; e.target.value = ""; if (!f) return; try { imported.mutate(JSON.parse(await f.text())); } catch { toast("That file is not valid JSON.", "red"); } }} />
      <Button onClick={() => file.current?.click()}><Upload />Import</Button><Button variant="primary" onClick={() => go("workflows", "new")}><Plus />New workflow</Button></div>}>
      {data?.length === 0 ? <Empty title="No workflows yet"><p>Start from a template, or build one from scratch.</p><Button className="mt-4" onClick={() => go("templates")}>See templates</Button></Empty> : (
        <ul className="divide-y divide-line border-t border-line">{data?.map((w) => (
          <li key={w.id} className="flex items-center gap-3 py-1">
            <button type="button" onClick={() => go("workflows", w.id)} className="min-w-0 flex-1 rounded px-2 py-3 text-left hover:bg-panel"><span className="font-display text-lg font-semibold">{w.name}</span><span className="block text-muted">{w.description}</span></button>
            <span className="hidden text-sm text-muted sm:block">{w.steps} {w.steps === 1 ? "step" : "steps"}, version {w.version}</span>
            <Tip text="Duplicate"><Button variant="quiet" size="icon" aria-label={`Duplicate ${w.name}`} onClick={() => copy.mutate(w.id)}><Copy /></Button></Tip>
          </li>))}</ul>)}
      <Recent />
    </Page>
  );
}

function Recent() {
  const { go } = useStore();
  const { data } = useGet<{ id: string; prompt: string; status: keyof typeof STATUS; created_at: string }[]>("/tasks?q=Run%20the%20workflow&limit=8");
  if (!data?.length) return null;
  return <section className="mt-10"><h2 className="mb-2 font-display text-lg">Recent runs</h2><ul>{data.map((t) => <li key={t.id}><button type="button" onClick={() => go("runs", t.id)} className="flex w-full justify-between gap-4 rounded px-2 py-1.5 text-left hover:bg-panel"><span>{t.prompt}</span><span className="shrink-0 text-sm"><span className={TONE[STATUS[t.status].tone]}>{STATUS[t.status].label}</span><span className="text-faint">, {ago(t.created_at)}</span></span></button></li>)}</ul></section>;
}
