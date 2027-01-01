"""Planning pipeline as a LangGraph graph: recall -> offline rules -> language model -> validation.

Only the user's own words, tool descriptions and the names of approved resources reach the model.
Document and web text never does.
"""

from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from backend.agents.providers import ProviderError
from backend.agents.rules import Clarify, plan_offline
from backend.database.db import now
from backend.execution import plan as plans
from backend.execution.plan import Plan, PlanError
from backend.tools.registry import REGISTRY

if TYPE_CHECKING:
    from backend.services import Services

MAX_MODEL_TRIES = 3


class PlanningFailed(ValueError):
    pass


class State(TypedDict, total=False):
    services: Any
    prompt: str
    attachments: list[str]
    memories: list[str]
    plan: Plan | None
    problem: str
    clarify: str
    messages: list[dict]
    tries: int


def recall(st: State) -> State:
    """Memory Agent: preferences the user saved, most recent first."""
    rows = st["services"].db.all("SELECT content FROM memory_entries WHERE expires_at IS NULL OR expires_at>? ORDER BY id DESC LIMIT 20",
                                 (now(),))
    return {"memories": [r["content"] for r in rows]}




def intent(st: State) -> State:
    """Intent Agent, offline part."""
    try:
        return {"plan": plan_offline(st["services"], st["prompt"], st["attachments"])}
    except Clarify as e:
        return {"clarify": str(e)}
    except (PlanError, ValidationError) as e:
        return {"problem": str(e)}


def _catalogue(s: Services) -> str:
    tools = [{"name": t.name, "does": t.description, "input": t.input.model_json_schema().get("properties", {}),
              "required": t.input.model_json_schema().get("required", []), "output_fields": list(t.output.model_fields)}
             for t in REGISTRY.values()]
    return json.dumps(tools, separators=(",", ":"))


def _system(s: Services, memories: list[str]) -> str:
    folders = sorted({g["resource"] for g in s.policy.grants("folder")})
    known = [f"{n.capitalize()} = {p}" for n, p in s.config.known_folders().items() if p.is_dir()]
    local = {"applications": s.db.all("SELECT id,name FROM applications"), "commands": s.db.all("SELECT id,name FROM dev_commands"),
             "granted_folders": folders, "known_folders": known}
    at = datetime.now(s.timezone())
    return f"""You plan desktop tasks for IntentOS. You do not run anything: your plan is checked, shown to the user and run by other code.
Reply with one JSON object, either {{"clarification": "a question"}} or:
{{"goal": "...", "assumptions": ["..."], "steps": [{{"id": "s1", "tool": "files.search", "title": "...", "args": {{}}, "depends_on": [{{"step": "s0"}}]}}]}}
Rules:
- Use only the tools listed. If they cannot do all of the request, return a clarification that says what is not possible.
- Refer to earlier output as "{{{{s1.paths}}}}", using only the listed output_fields. Never invent file paths, email addresses, ids or URLs.
- applications and commands can only be used by the ids listed. Shell commands are not available.
- Prefer the fewest steps. Use files.search to select files before moving, copying, removing or attaching them.
- Do not add a step the user did not ask for.
The time is {at.isoformat(timespec='minutes')} ({at:%A}).
Tools: {_catalogue(s)}
On this computer: {json.dumps(local)}
Saved preferences: {json.dumps(memories)}"""


def model(st: State) -> State:
    """Planner Agent: asks the language model, feeding back validation errors."""
    s: Services = st["services"]
    provider = s.provider()
    assert provider
    messages = st.get("messages") or [
        {"role": "system", "content": _system(s, st.get("memories", []))},
        {"role": "user", "content": st["prompt"] + (f"\n\nAttached files: {json.dumps(st['attachments'])}" if st["attachments"] else "")}]
    if st.get("problem"):
        messages = [*messages, {"role": "user", "content": f"That plan was rejected: {st['problem']} Reply with a corrected JSON object."}]
    try:
        raw = provider.complete_json(messages)
    except ProviderError as e:
        # The offline parser's question is more useful than a connection error.
        return {"tries": MAX_MODEL_TRIES, "clarify": st.get("clarify") or str(e), "plan": None}
    messages = [*messages, {"role": "assistant", "content": json.dumps(raw)}]
    out: State = {"messages": messages, "tries": st.get("tries", 0) + 1, "problem": "", "clarify": "", "plan": None}
    if question := raw.get("clarification"):
        return {**out, "clarify": str(question)[:500]}
    try:
        raw.pop("planner", None)
        raw.pop("vars", None)
        return {**out, "plan": Plan.model_validate({**raw, "goal": str(raw.get("goal") or st["prompt"])[:500], "planner": provider.label})}
    except ValidationError as e:
        first = e.errors()[0]
        return {**out, "problem": f"{'.'.join(map(str, first['loc']))}: {first['msg']}."}


def check(st: State) -> State:
    plan = st.get("plan")
    if not plan:
        return {}
    try:
        return {"plan": plans.validate(plan), "problem": ""}
    except PlanError as e:
        return {"plan": None, "problem": str(e)}


def route(st: State) -> str:
    if st.get("plan"):
        return "done"
    asked_model = st.get("tries", 0) > 0
    if asked_model and (st.get("clarify") or st["tries"] >= MAX_MODEL_TRIES):
        return "done"
    return "model" if st["services"].provider() else "done"


@lru_cache(maxsize=1)
def graph():
    g = StateGraph(State)
    for name, fn in (("recall", recall), ("intent", intent), ("model", model), ("check", check)):
        g.add_node(name, fn)
    g.add_edge(START, "recall")
    g.add_edge("recall", "intent")
    g.add_edge("intent", "check")
    g.add_conditional_edges("check", route, {"model": "model", "done": END})
    g.add_edge("model", "check")
    return g.compile()


def build_plan(s: Services, prompt: str, attachments: list[str]) -> Plan:
    for a in attachments:
        if not Path(a).is_absolute():
            raise PlanningFailed("Attachments need a full path.")
    st = graph().invoke({"services": s, "prompt": prompt, "attachments": attachments})
    if st.get("plan"):
        return st["plan"]
    if st.get("clarify"):
        raise PlanningFailed(st["clarify"])
    if st.get("tries"):
        raise PlanningFailed(f"The AI provider did not produce a usable plan. {st.get('problem', '')}".strip())
    raise PlanningFailed("I could not understand all of that without an AI provider, so nothing was done. "
                         "Try one action at a time, or connect Groq or Ollama in AI settings.")
