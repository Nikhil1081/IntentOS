import type { Graph, GraphNode, JsonSchema, ToolInfo } from "@intentos/schemas";

/** A short id that is unique in the graph and readable in references such as {{search_2.paths}}. */
export function newId(tool: string, taken: string[]): string {
  const base = (tool.split(".")[1] ?? "step").replace(/[^a-z0-9]/gi, "_");
  if (!taken.includes(base)) return base;
  let n = 2;
  while (taken.includes(`${base}_${n}`)) n++;
  return `${base}_${n}`;
}

export function upstream(graph: Graph, id: string): GraphNode[] {
  const seen = new Set<string>();
  const visit = (n: string) => { for (const e of graph.edges) if (e.target === n && !seen.has(e.source)) { seen.add(e.source); visit(e.source); } };
  visit(id);
  return graph.nodes.filter((n) => seen.has(n.id) && n.kind === "action");
}

export const wouldLoop = (graph: Graph, source: string, target: string) => source === target || upstream({ ...graph, edges: [...graph.edges, { source, target, branch: null }] }, source).some((n) => n.id === source);

/** Values a step can use: the workflow's own inputs and the output fields of earlier steps. */
export function references(graph: Graph, id: string, tools: ToolInfo[]): { value: string; label: string }[] {
  return [
    ...graph.variables.map((v) => ({ value: `{{vars.${v.name}}}`, label: `Input: ${v.label || v.name}` })),
    ...upstream(graph, id).flatMap((n) => Object.keys(tools.find((t) => t.name === n.tool)?.output_schema.properties ?? {}).map((f) => ({ value: `{{${n.id}.${f}}}`, label: `${n.title}: ${f.replaceAll("_", " ")}` }))),
  ];
}

export type FieldKind = "text" | "long" | "number" | "boolean" | "choice" | "list";
export function fieldKind(name: string, s: JsonSchema): FieldKind {
  const core = s.anyOf?.find((x) => x.type !== "null") ?? s;
  if (core.enum) return "choice";
  if (core.type === "array") return "list";
  if (core.type === "boolean") return "boolean";
  if (core.type === "integer" || core.type === "number") return "number";
  return ["body", "content", "text", "message"].includes(name) ? "long" : "text";
}
export const choices = (s: JsonSchema) => (s.anyOf?.find((x) => x.enum) ?? s).enum ?? [];

/** Turn what was typed into the value the tool expects. References stay as text. */
export function parseField(kind: FieldKind, raw: string): unknown {
  if (raw === "") return undefined;
  if (kind === "list") {
    const items = raw.split("\n").map((x) => x.trim()).filter(Boolean);
    return items.length === 1 && /^\{\{[^}]+\}\}$/.test(items[0]) ? items[0] : items;
  }
  return kind === "number" && !raw.includes("{{") && !Number.isNaN(Number(raw)) ? Number(raw) : raw;
}
export const showField = (v: unknown) => (v === undefined || v === null ? "" : Array.isArray(v) ? v.join("\n") : typeof v === "object" ? JSON.stringify(v) : String(v));
