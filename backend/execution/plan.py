"""Plan schema, validation, and references between steps.

A value such as "{{find.paths}}" is replaced by an earlier step's output. This is substitution
only: nothing is evaluated.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.tools.registry import REGISTRY

REF = re.compile(r"\{\{\s*([A-Za-z][A-Za-z0-9_]*)((?:\.[A-Za-z0-9_]+)*)\s*\}\}")


class PlanError(ValueError):
    pass


class Dep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: str
    branch: bool | None = None


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,40}$")
    tool: str
    title: str = Field("", max_length=200)
    args: dict[str, Any] = {}
    depends_on: list[Dep] = []
    join: Literal["all", "any"] = "all"


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: str = Field(max_length=500)
    steps: list[Step] = Field(min_length=1, max_length=50)
    vars: dict[str, Any] = {}
    assumptions: list[str] = []
    planner: str = "offline"


def refs(value: Any) -> set[tuple[str, str]]:
    """(step, first field) pairs mentioned anywhere in a value."""
    if isinstance(value, str):
        return {(m[1], m[2].split(".")[1] if m[2] else "") for m in REF.finditer(value)}
    if isinstance(value, dict):
        return set().union(*(refs(v) for v in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(refs(v) for v in value)) if value else set()
    return set()


def resolve(value: Any, scope: dict[str, Any]) -> Any:
    if isinstance(value, str):
        if (m := REF.fullmatch(value.strip())) is not None:
            return _lookup(m, scope)
        return REF.sub(lambda m: _text(_lookup(m, scope)), value)
    if isinstance(value, dict):
        return {k: resolve(v, scope) for k, v in value.items()}
    if isinstance(value, list):
        out = []
        for v in value:
            r = resolve(v, scope)
            # ["{{a.paths}}", "x"] flattens, so lists of results can be combined.
            out.extend(r) if isinstance(r, list) and isinstance(v, str) else out.append(r)
        return out
    return value


def _text(v: Any) -> str:
    if isinstance(v, list):
        return "\n".join(f"- {_text(x)}" for x in v)
    return json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else str(v)


def _lookup(m: re.Match, scope: dict[str, Any]) -> Any:
    name, path = m[1], m[2].split(".")[1:]
    if name not in scope:
        raise PlanError(f"'{m[0]}' refers to a step that has not produced a result.")
    value = scope[name]
    for part in path:
        try:
            value = value[int(part)] if isinstance(value, list) else value[part]
        except (KeyError, IndexError, ValueError, TypeError):
            raise PlanError(f"'{m[0]}' has no value. The earlier step may have found nothing.") from None
    return value


def ancestors(plan: Plan) -> dict[str, set[str]]:
    """Also checks for unknown dependencies and cycles."""
    steps = {s.id: s for s in plan.steps}
    if len(steps) != len(plan.steps):
        raise PlanError("Two steps share an id.")
    done: dict[str, set[str]] = {}

    def visit(sid: str, trail: tuple[str, ...]) -> set[str]:
        if sid in trail:
            raise PlanError("The steps depend on each other in a circle.")
        if sid not in done:
            out: set[str] = set()
            for d in steps[sid].depends_on:
                if d.step not in steps:
                    raise PlanError(f"Step '{sid}' depends on '{d.step}', which does not exist.")
                out |= {d.step} | visit(d.step, (*trail, sid))
            done[sid] = out
        return done[sid]

    for sid in steps:
        visit(sid, ())
    return done


def ordered(plan: Plan) -> list[Step]:
    before, out, placed = ancestors(plan), [], set()
    pending = list(plan.steps)
    while pending:
        nxt = next(s for s in pending if before[s.id] <= placed)
        out.append(nxt)
        placed.add(nxt.id)
        pending.remove(nxt)
    return out


def validate(plan: Plan) -> Plan:
    # Referring to a step implies depending on it.
    ids = {s.id for s in plan.steps}
    if "vars" in ids:
        raise PlanError("'vars' is a reserved step id.")
    for s in plan.steps:
        known = {d.step for d in s.depends_on}
        for name, _ in refs(s.args):
            if name != "vars" and name not in known:
                if name not in ids:
                    raise PlanError(f"Step '{s.id}' refers to '{name}', which does not exist.")
                if s.join == "all":
                    s.depends_on.append(Dep(step=name))
    before = ancestors(plan)
    for s in plan.steps:
        tool = REGISTRY.get(s.tool)
        if not tool:
            raise PlanError(f"There is no tool called '{s.tool}'.")
        for name, field in refs(s.args):
            if name == "vars":
                if field not in plan.vars:
                    raise PlanError(f"Step '{s.id}' uses the variable '{field}', which is not defined.")
            elif name not in before[s.id]:
                raise PlanError(f"Step '{s.id}' uses '{name}' before it runs.")
            elif field and field not in REGISTRY[next(x.tool for x in plan.steps if x.id == name)].output.model_fields:
                raise PlanError(f"'{name}' does not produce '{field}'.")
        dynamic = {k for k, v in s.args.items() if refs(v)}
        try:
            tool.input.model_validate({k: v for k, v in s.args.items() if k not in dynamic})
        except ValidationError as e:
            problems = [x for x in e.errors() if not (x["type"] == "missing" and x["loc"][0] in dynamic)]
            if problems:
                p = problems[0]
                raise PlanError(f"Step '{s.id}' ({s.tool}): {'.'.join(map(str, p['loc']))}: {p['msg']}") from None
        if unknown := dynamic - set(tool.input.model_fields):
            raise PlanError(f"Step '{s.id}' ({s.tool}) has no input called '{sorted(unknown)[0]}'.")
        s.title = s.title or tool.title
    plan.steps = ordered(plan)
    return plan


def tainted_args(plan: Plan, step_id: str) -> set[str]:
    """Inputs of a step whose text originates in a document, web page, clipboard or command output."""
    steps = {s.id: s for s in plan.steps}
    memo: dict[str, set[str]] = {}

    def args_of(sid: str) -> set[str]:
        if sid in memo:
            return memo[sid]
        memo[sid] = set()
        bad = set()
        for key, value in steps[sid].args.items():
            for name, field in refs(value):
                if name not in steps:
                    continue
                source = REGISTRY[steps[name].tool]
                dirty = source.untrusted_output or bool(args_of(name))
                if dirty and field not in source.trusted_fields:
                    bad.add(key)
        memo[sid] = bad
        return bad

    return args_of(step_id)


def fingerprint(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
