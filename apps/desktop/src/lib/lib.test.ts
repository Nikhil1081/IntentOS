import type { Graph, Grant, ToolInfo } from "@intentos/schemas";
import { describe, expect, it } from "vitest";
import { foldersFrom } from "../screens/Permissions";
import { parseEvents } from "./api";
import { ago, bytes, describeCron, fileName } from "./format";
import { fieldKind, newId, parseField, references, wouldLoop } from "./graph";

const graph: Graph = {
  nodes: [{ id: "start", kind: "trigger", title: "When run", args: {}, position: { x: 0, y: 0 } }, ...["a", "b", "c"].map((id) => ({ id, kind: "action" as const, tool: "files.search", title: id.toUpperCase(), args: {}, position: { x: 0, y: 0 } }))],
  edges: [{ source: "start", target: "a", branch: null }, { source: "a", target: "b", branch: null }], variables: [{ name: "folder", label: "Folder", default: "" }],
};
const tools = [{ name: "files.search", output_schema: { properties: { paths: {}, count: {} } } }] as unknown as ToolInfo[];

describe("workflow graph", () => {
  it("finds loops", () => { expect(wouldLoop(graph, "b", "a")).toBe(true); expect(wouldLoop(graph, "a", "a")).toBe(true); expect(wouldLoop(graph, "b", "c")).toBe(false); });
  it("offers only inputs and earlier results", () => expect(references(graph, "b", tools).map((r) => r.value)).toEqual(["{{vars.folder}}", "{{a.paths}}", "{{a.count}}"]));
  it("makes unique ids", () => expect(newId("files.search", ["search", "search_2"])).toBe("search_3"));
  it("parses fields by type", () => {
    expect(parseField("list", "a\n\nb ")).toEqual(["a", "b"]); expect(parseField("list", "{{a.paths}}")).toBe("{{a.paths}}");
    expect(parseField("number", "5")).toBe(5); expect(parseField("number", "{{vars.n}}")).toBe("{{vars.n}}"); expect(parseField("text", "")).toBeUndefined();
    expect(fieldKind("limit", { anyOf: [{ type: "integer" }, { type: "null" }] })).toBe("number");
  });
});
describe("formatting", () => {
  it("describes schedules", () => { expect(describeCron("5 9 * * 1-5")).toBe("Weekdays at 09:05"); expect(describeCron("0 18 * * 5")).toBe("Every Friday at 18:00"); expect(describeCron("*/5 * * * *")).toBe("*/5 * * * *"); });
  it("handles Windows paths and sizes", () => { expect(fileName("C:\\Users\\N\\a.pdf")).toBe("a.pdf"); expect(bytes(1_500_000)).toBe("1.5 MB"); expect(bytes(0)).toBe("0 B"); });
  it("shows recent times", () => expect(ago("2027-01-01T00:00:00Z", Date.parse("2027-01-01T00:05:00Z"))).toBe("5 min ago"));
});
it("keeps an unfinished event for the next read", () => {
  const r = parseEvents(': hi\n\nid: 1\ndata: {"id":1,"type":"x"}\n\nid: 2\ndata: {"i');
  expect(r.events).toEqual([{ id: 1, type: "x" }]); expect(r.rest).toBe('id: 2\ndata: {"i');
});
it("shows the highest access level per folder", () => {
  const g = (id: number, capability: string) => ({ id, resource_type: "folder", resource: "/d", capability, scope: "persistent", granted_at: "" }) as Grant;
  expect(foldersFrom([g(1, "read"), g(2, "delete")])).toEqual([{ path: "/d", level: "delete", session: false, ids: [1, 2] }]);
});
