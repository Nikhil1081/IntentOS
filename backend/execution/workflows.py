"""Saved workflows: graph schema, compilation to a plan, versions, import and export."""

from __future__ import annotations

import json
import re
import uuid
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.database.db import dumps, now
from backend.execution import plan as plans
from backend.execution.plan import Dep, Plan, PlanError, Step

if TYPE_CHECKING:
    from backend.services import Services

FORMAT = "intentos.workflow/1"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Position(_Strict):
    x: float = 0
    y: float = 0


class Node(_Strict):
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,40}$")
    kind: Literal["trigger", "action"]
    tool: str | None = None
    title: str = Field("", max_length=200)
    args: dict[str, Any] = {}
    position: Position = Position()

    @model_validator(mode="after")
    def tool_matches_kind(self):
        if (self.kind == "action") != bool(self.tool):
            raise ValueError("an action needs a tool, and a trigger has none")
        return self


class Edge(_Strict):
    source: str
    target: str
    branch: bool | None = None


class Variable(_Strict):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,40}$")
    label: str = Field("", max_length=100)
    default: Any = ""


class Graph(_Strict):
    nodes: list[Node] = Field(min_length=1, max_length=60)
    edges: list[Edge] = Field([], max_length=200)
    variables: list[Variable] = Field([], max_length=30)


class WorkflowFile(_Strict):
    format: Literal["intentos.workflow/1"]
    name: str = Field(min_length=1, max_length=100)
    description: str = Field("", max_length=1000)
    graph: Graph


def compile_graph(graph: Graph, name: str, params: dict[str, Any] | None = None) -> Plan:
    nodes = {n.id: n for n in graph.nodes}
    if len(nodes) != len(graph.nodes):
        raise PlanError("Two nodes share an id.")
    values = {v.name: v.default for v in graph.variables}
    if unknown := set(params or {}) - set(values):
        raise PlanError(f"This workflow has no input called '{sorted(unknown)[0]}'.")
    values |= params or {}
    incoming: dict[str, list[Dep]] = {n: [] for n in nodes}
    for e in graph.edges:
        if e.source not in nodes or e.target not in nodes:
            raise PlanError("A connection points to a node that does not exist.")
        if nodes[e.target].kind == "trigger":
            raise PlanError("Nothing can lead into a trigger.")
        if nodes[e.source].kind == "trigger":
            continue
        is_condition = nodes[e.source].tool == "control.condition"
        if (e.branch is not None) != is_condition:
            raise PlanError("Connections from a condition need a yes or no branch, and other connections have none.")
        incoming[e.target].append(Dep(step=e.source, branch=e.branch))
    actions = [n for n in graph.nodes if n.kind == "action"]
    if not actions:
        raise PlanError("Add at least one action.")
    steps = [Step(id=n.id, tool=n.tool or "", title=n.title, args=n.args, depends_on=incoming[n.id]) for n in actions]
    plan = Plan(goal=f"Run the workflow “{name}”", steps=steps, vars=values, planner="workflow")
    # After a condition, paths can merge again. A merge point runs when any path reaches it.
    before = plans.ancestors(plan)
    conditions = {n.id for n in actions if n.tool == "control.condition"}
    for s in plan.steps:
        if len(s.depends_on) > 1 and before[s.id] & conditions:
            s.join = "any"
    return plans.validate(plan)


class Workflows:
    def __init__(self, services: Services):
        self.s, self.db = services, services.db

    @staticmethod
    def hash(graph_json: str) -> str:
        return plans.fingerprint(json.loads(graph_json))

    def save(self, name: str, graph: Graph, description: str = "", workflow_id: str | None = None) -> dict:
        compile_graph(graph, name)
        body = graph.model_dump_json()
        with self.db.tx() as c:
            clash = c.execute("SELECT id FROM workflows WHERE name=? AND id<>?", (name, workflow_id or "")).fetchone()
            if clash:
                raise ValueError(f"You already have a workflow called “{name}”.")
            if workflow_id:
                old = c.execute("SELECT * FROM workflows WHERE id=?", (workflow_id,)).fetchone()
                if not old:
                    raise KeyError(workflow_id)
                version = old["version"] + (self.hash(old["graph_json"]) != self.hash(body))
                c.execute("UPDATE workflows SET name=?, description=?, graph_json=?, version=?, updated_at=? WHERE id=?",
                          (name, description, body, version, now(), workflow_id))
            else:
                workflow_id, version = uuid.uuid4().hex[:12], 1
                c.execute("INSERT INTO workflows VALUES(?,?,?,?,?,?,?)", (workflow_id, name, description, body, version, now(), now()))
            c.execute("INSERT OR IGNORE INTO workflow_versions VALUES(?,?,?,?,?)", (workflow_id, version, body, self.hash(body), now()))
            self.s.audit.record("user", "workflow.saved", name, "ok", version=version)
        return self.get(workflow_id)

    def get(self, workflow_id: str) -> dict:
        w = self.db.one("SELECT * FROM workflows WHERE id=?", (workflow_id,))
        if not w:
            raise KeyError(workflow_id)
        w["graph"] = json.loads(w.pop("graph_json"))
        w["versions"] = self.db.all("SELECT version, created_at FROM workflow_versions WHERE workflow_id=? ORDER BY version DESC", (workflow_id,))
        w["runs"] = self.db.all("SELECT * FROM workflow_runs WHERE workflow_id=? ORDER BY started_at DESC LIMIT 20", (workflow_id,))
        return w

    def list(self) -> list[dict]:
        rows = self.db.all("SELECT id,name,description,version,updated_at,graph_json FROM workflows ORDER BY updated_at DESC")
        for r in rows:
            g = json.loads(r.pop("graph_json"))
            r["steps"] = sum(n["kind"] == "action" for n in g["nodes"])
            r["variables"] = g["variables"]
        return rows

    def version(self, workflow_id: str, version: int) -> dict:
        r = self.db.one("SELECT * FROM workflow_versions WHERE workflow_id=? AND version=?", (workflow_id, version))
        if not r:
            raise KeyError(workflow_id)
        return {"version": r["version"], "created_at": r["created_at"], "graph": json.loads(r["graph_json"])}

    def delete(self, workflow_id: str) -> None:
        w = self.get(workflow_id)
        self.db.execute("DELETE FROM workflows WHERE id=?", (workflow_id,))
        self.s.audit.record("user", "workflow.deleted", w["name"])

    def export(self, workflow_id: str) -> dict:
        w = self.get(workflow_id)
        return {"format": FORMAT, "name": w["name"], "description": w["description"], "graph": w["graph"]}

    def import_(self, data: WorkflowFile) -> dict:
        name, n = data.name, 2
        while self.db.one("SELECT 1 FROM workflows WHERE name=?", (name,)):
            name, n = f"{data.name} ({n})", n + 1
        return self.save(name, data.graph, data.description)

    def plan(self, workflow_id: str, params: dict[str, Any] | None = None) -> Plan:
        w = self.get(workflow_id)
        plan = compile_graph(Graph.model_validate(w["graph"]), w["name"], params)
        plan.planner = f"workflow:{workflow_id}:{w['version']}"
        return plan

    def run(self, workflow_id: str, params: dict[str, Any] | None = None, trigger: str = "user", preapproved: bool = False) -> str:
        w = self.get(workflow_id)
        return self.s.engine.submit(f"Run the workflow “{w['name']}”", source="user" if trigger == "user" else "schedule",
                                    plan=self.plan(workflow_id, params), preapproved=preapproved)

    def link(self, task_id: str, plan: Plan) -> None:
        """Record a run for a task whose plan came from a workflow."""
        m = re.fullmatch(r"workflow:(\w+):(\d+)", plan.planner)
        if m and not self.db.one("SELECT 1 FROM workflow_runs WHERE task_id=?", (task_id,)):
            t = self.db.one("SELECT source,status FROM tasks WHERE id=?", (task_id,)) or {}
            self.db.execute("INSERT INTO workflow_runs(id,workflow_id,version,task_id,trigger,params,status,started_at) VALUES(?,?,?,?,?,?,?,?)",
                            (uuid.uuid4().hex[:12], m[1], int(m[2]), task_id, t.get("source"), dumps(plan.vars), t.get("status"), now()))

    def find(self, text: str) -> dict | None:
        from backend.tools.files import fold

        def key(t: str) -> list[str]:
            return [w for w in re.findall(r"[a-z0-9]+", fold(t)) if w not in ("my", "the", "saved", "workflow", "a")]

        want = key(text)
        rows = self.list()
        return (next((w for w in rows if key(w["name"]) == want), None)
                or next((w for w in rows if want and set(want) <= set(key(w["name"]))), None))
