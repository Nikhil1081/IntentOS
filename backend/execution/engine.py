"""The execution engine.

Plans are made once, approved by hash, and then carried out by this code without consulting a
language model again. SQLite is the source of truth: every state change is committed before and
after work happens, so an interrupted run can be picked up where it stopped.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from backend.agents import recovery, verifier
from backend.agents.planning import PlanningFailed, build_plan
from backend.database.db import dumps, now
from backend.execution import plan as plans
from backend.execution.plan import Plan, PlanError
from backend.execution.state import ACTIVE, InvalidTransition, transition
from backend.policies.engine import Decision, PolicyError
from backend.tools.base import (
    Cancelled,
    NothingToDo,
    Preview,
    Tool,
    ToolContext,
    ToolError,
    _move,
    unique,
)
from backend.tools.registry import REGISTRY

if TYPE_CHECKING:
    from backend.services import Services

log = logging.getLogger(__name__)
_JSON = ("input", "preview", "policy", "output", "verification")


class Conflict(ValueError):
    """The request does not fit the task's current state."""


@dataclass
class Control:
    cancel: threading.Event = field(default_factory=threading.Event)
    pause: threading.Event = field(default_factory=threading.Event)
    finished: threading.Event = field(default_factory=threading.Event)


class Engine:
    def __init__(self, services: Services):
        self.s = services
        self.db = services.db
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="task")
        self._controls: dict[str, Control] = {}
        self._lock = threading.RLock()
        self._changes = threading.Lock()  # one file-changing step at a time
        self._closing = False

    # reading --------------------------------------------------------------
    def steps(self, task_id: str, version: int | None = None) -> list[dict]:
        rows = self.db.all(
            "SELECT * FROM task_steps WHERE task_id=? AND plan_version=COALESCE(?, (SELECT plan_version FROM tasks WHERE id=?)) "
            "ORDER BY position", (task_id, version, task_id))
        for r in rows:
            for k in _JSON:
                r[k] = json.loads(r[k]) if r[k] else None
        return rows

    def task(self, task_id: str) -> dict:
        t = self.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        if not t:
            raise KeyError(task_id)
        t["attachments"] = json.loads(t["attachments"])
        p = self.db.one("SELECT * FROM plans WHERE task_id=? AND version=?", (task_id, t["plan_version"]))
        t["plan"] = json.loads(p["plan_json"]) if p else None
        t["steps"] = self.steps(task_id)
        waiting = next((s for s in t["steps"] if s["status"] == "AWAITING_APPROVAL"), None)
        t["approval"] = None
        if t["status"] == "AWAITING_APPROVAL" and p:
            scope = [waiting] if waiting else t["steps"]
            t["approval"] = {
                "hash": self._step_hash(waiting) if waiting else p["plan_hash"],
                "step": waiting["step_key"] if waiting else None,
                "confirm": [s["step_key"] for s in scope if (s["policy"] or {}).get("effect") == "confirm"],
                "blocked": [{"step": s["step_key"], "reason": s["policy"]["reason"], "missing": s["policy"]["missing"]}
                            for s in scope if (s["policy"] or {}).get("effect") == "deny"],
            }
        t["can_undo"] = t["status"] not in ("EXECUTING", "VERIFYING") and bool(
            self.db.one("SELECT 1 FROM file_ops WHERE task_id=? AND status='done' LIMIT 1", (task_id,)))
        return t

    def list(self, query: str = "", status: str | None = None, limit: int = 50, offset: int = 0) -> list[dict]:
        sql = "SELECT id,prompt,status,source,summary,error,created_at,updated_at FROM tasks WHERE prompt LIKE ? ESCAPE '\\'"
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params: list[Any] = [f"%{escaped}%"]
        if status:
            sql, params = sql + " AND status=?", [*params, status]
        return self.db.all(sql + " ORDER BY created_at DESC LIMIT ? OFFSET ?", (*params, limit, offset))

    @staticmethod
    def _step_hash(step: dict) -> str:
        return plans.fingerprint([step["step_key"], step["tool_name"], step["preview"]])

    # helpers --------------------------------------------------------------
    def _go(self, task_id: str, to: str, actor: str = "engine", **fields) -> None:
        with self.db.tx():
            before = transition(self.db, task_id, to, **fields)
            self.s.audit.record(actor, "task." + to.lower(), task_id, "ok", previous=before,
                                **({"reason": fields["error"]} if fields.get("error") else {}))
        self.db.on_commit(lambda: self.s.events.publish("task.updated", task_id=task_id, status=to))

    def _step(self, row: dict, **fields) -> None:
        row.update(fields)
        values = {k: dumps(v) if k in _JSON and v is not None else v for k, v in fields.items()}
        self.db.execute(f"UPDATE task_steps SET {', '.join(f'{k}=?' for k in values)} WHERE id=?", (*values.values(), row["id"]))
        if "status" in fields:
            event = {"task_id": row["task_id"], "step": row["step_key"], "status": fields["status"]}
            self.db.on_commit(lambda: self.s.events.publish("step.updated", **event))

    def _settle(self, task_id: str) -> None:
        """Wait for a worker that is just finishing, before changing the task's state."""
        if (old := self._controls.get(task_id)) and not old.finished.wait(8):
            raise Conflict("This task is still finishing its last step. Try again in a moment.")

    def _submit(self, task_id: str, fn, *args) -> None:
        with self._lock:
            if self._closing:
                raise Conflict("IntentOS is closing.")
            control = self._controls[task_id] = Control()

        def work() -> None:
            try:
                fn(task_id, control, *args)
            except InvalidTransition as e:
                log.info("task %s: %s", task_id, e)  # cancelled while it was being planned
            except Exception:
                log.exception("task %s stopped unexpectedly", task_id)
                try:
                    self._go(task_id, "FAILED", error="IntentOS hit an internal problem. See the diagnostics log.", error_code="internal")
                except (InvalidTransition, KeyError):
                    pass
            finally:
                self.db.close()
                control.finished.set()

        self._pool.submit(work)

    def wait(self, task_id: str, timeout: float = 30) -> dict:
        """Block until background work on a task has settled."""
        if control := self._controls.get(task_id):
            control.finished.wait(timeout)
        return self.task(task_id)

    # planning -------------------------------------------------------------
    def submit(self, prompt: str, attachments: list[str] | None = None, source: str = "user",
               plan: Plan | None = None, preapproved: bool = False) -> str:
        if self.s.setting("halted"):
            raise Conflict("Emergency stop is active. Resume IntentOS first.")
        task_id = uuid.uuid4().hex[:12]
        with self.db.tx() as c:
            c.execute("INSERT INTO tasks(id,prompt,status,source,attachments,created_at,updated_at) VALUES(?,?,'CREATED',?,?,?,?)",
                      (task_id, prompt, source, dumps(attachments or []), now(), now()))
            self.s.audit.record("user" if source == "user" else source, "task.created", task_id, "ok", prompt=prompt[:500])
        self.s.events.publish("task.updated", task_id=task_id, status="CREATED")
        self._submit(task_id, self._plan, plan, preapproved)
        return task_id

    def _plan(self, task_id: str, control: Control, plan: Plan | None, preapproved: bool) -> None:
        self._go(task_id, "PLANNING", "planner")
        t = self.db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
        assert t
        try:
            plan = plans.validate(plan) if plan else build_plan(self.s, t["prompt"], json.loads(t["attachments"]))
        except (PlanningFailed, PlanError, ToolError) as e:
            return self._go(task_id, "FAILED", "planner", error=str(e), error_code="needs_clarification")
        if control.cancel.is_set():
            return None
        try:
            self._save_plan(task_id, plan)
        except NothingToDo as e:
            return self._go(task_id, "FAILED", "planner", error=str(e), error_code="nothing_to_do")
        self.s.workflows.link(task_id, plan)
        t2 = self.task(task_id)
        if t2["approval"] and not t2["approval"]["blocked"]:
            reads = all(REGISTRY[s.tool].risk == "read" and not REGISTRY[s.tool].confirm for s in plan.steps)
            if preapproved or (reads and self.s.setting("auto_run_read_only_plans")):
                # Steps needing confirmation still stop for the user, even in a pre-approved workflow.
                self._start(task_id, t2["approval"]["hash"], "schedule" if preapproved else "policy", "auto")
                self._run(task_id, control)
        return None

    def _save_plan(self, task_id: str, plan: Plan) -> None:
        """Attach a policy decision and a concrete preview to every step, and fix them with a hash."""
        scope: dict[str, Any] = {"vars": plan.vars}
        prepared, before = [], plans.ancestors(plan)
        choices = {x.id for x in plan.steps if x.tool == "control.condition"}
        for step in plan.steps:
            tool, args, preview = REGISTRY[step.tool], None, None
            ctx = ToolContext(self.s, task_id, step.id, dry_run=True)
            decision = self.s.policy.check_taint(tool, plans.tainted_args(plan, step.id))
            if decision is None:
                try:
                    args = tool.input.model_validate(plans.resolve(step.args, scope))
                    decision = self.s.policy.evaluate(tool, tool.requirements(args, ctx))
                    if decision.effect != "deny":
                        preview = tool.preview(args, ctx) if tool.preview else None
                        if tool.dry_runnable and (out := self._dry_run(tool, args, ctx)) is not None:
                            scope[step.id] = out
                except PlanError:
                    # Depends on a result that only exists at run time: decided then.
                    decision = Decision("allow", "Checked when this step runs, because it depends on an earlier result.")
                except NothingToDo:
                    if not before[step.id] & choices:
                        raise
                    decision = Decision("allow", "Checked when this step runs, because it depends on a condition.")
                except ValidationError as e:
                    decision = Decision("deny", e.errors()[0]["msg"])
                except (ToolError, ValueError) as e:
                    decision = Decision("deny", str(e))
            prepared.append((step, decision.dict(), preview.model_dump() if preview else None))
        digest = plans.fingerprint([plan.model_dump(), [(p, v) for _, p, v in prepared]])
        with self.db.tx() as c:
            version = c.execute("SELECT plan_version FROM tasks WHERE id=?", (task_id,)).fetchone()[0] + 1
            c.execute("INSERT INTO plans(task_id,version,plan_json,plan_hash,created_at) VALUES(?,?,?,?,?)",
                      (task_id, version, plan.model_dump_json(), digest, now()))
            for i, (step, policy, preview) in enumerate(prepared):
                c.execute("INSERT INTO task_steps(task_id,plan_version,step_key,position,tool_name,title,input,preview,policy) "
                          "VALUES(?,?,?,?,?,?,?,?,?)",
                          (task_id, version, step.id, i, step.tool, step.title, dumps(step.args),
                           dumps(preview) if preview else None, dumps(policy)))
            self._go(task_id, "AWAITING_APPROVAL", "policy", plan_version=version, approved_hash=None, error=None, error_code=None)

    def _dry_run(self, tool: Tool, args: Any, ctx: ToolContext) -> dict | None:
        try:
            return self._call(tool, lambda: tool.run(args, ctx), ctx, limit=30).model_dump(mode="json")
        except Exception:
            return None  # the real run reports the problem

    def refresh(self, task_id: str) -> dict:
        """Re-check permissions and previews, for example after the user granted access."""
        self._settle(task_id)
        t = self.task(task_id)
        if t["status"] != "AWAITING_APPROVAL":
            raise Conflict("This task is not waiting for approval.")
        if any(s["status"] != "PENDING" for s in t["steps"]):
            waiting = next(s for s in t["steps"] if s["status"] == "AWAITING_APPROVAL")
            self._step(waiting, status="PENDING", preview=None)
            self._go(task_id, "EXECUTING")
            self._submit(task_id, self._run)
            return self.wait(task_id, 10)
        self._go(task_id, "PLANNING", "user")
        try:
            self._save_plan(task_id, Plan.model_validate(t["plan"]))
        except NothingToDo as e:
            self._go(task_id, "FAILED", "planner", error=str(e), error_code="nothing_to_do")
        return self.task(task_id)

    # approval ---------------------------------------------------------------
    def _start(self, task_id: str, digest: str, actor: str, decision: str) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO approvals(task_id,decision,content_hash,actor,timestamp) VALUES(?,?,?,?,?)",
                      (task_id, decision, digest, actor, now()))
            self._go(task_id, "EXECUTING", actor, approved_hash=digest)

    def approve(self, task_id: str, digest: str, confirmed: list[str] | None = None) -> dict:
        self._settle(task_id)
        t = self.task(task_id)
        a = t["approval"]
        if not a:
            raise Conflict("This task is not waiting for approval.")
        if a["hash"] != digest:
            raise Conflict("The plan changed since you opened it. Review it again.")
        if a["blocked"]:
            raise Conflict("The plan needs permissions that have not been granted: " + a["blocked"][0]["reason"])
        if missing := set(a["confirm"]) - set(confirmed or []):
            raise Conflict("Confirm these steps first: " + ", ".join(sorted(missing)))
        with self.db.tx() as c:
            for key in ([a["step"]] if a["step"] else a["confirm"]):
                c.execute("INSERT INTO approvals(task_id,step_id,decision,content_hash,actor,timestamp) VALUES(?,?,'approved',?,'user',?)",
                          (task_id, key, digest, now()))
            if a["step"]:
                row = next(s for s in t["steps"] if s["step_key"] == a["step"])
                self._step(row, status="PENDING")
                self._go(task_id, "EXECUTING", "user")
            else:
                self._start(task_id, digest, "user", "approved")
        self._submit(task_id, self._run)
        return self.task(task_id)

    def _approved(self, task_id: str, key: str, version: int) -> bool:
        plan = self.db.one("SELECT plan_hash FROM plans WHERE task_id=? AND version=?", (task_id, version))
        row = next(s for s in self.steps(task_id, version) if s["step_key"] == key)
        assert plan
        return bool(self.db.one("SELECT 1 FROM approvals WHERE task_id=? AND step_id=? AND decision='approved' AND content_hash IN (?,?)",
                                (task_id, key, plan["plan_hash"], self._step_hash(row))))

    # execution ----------------------------------------------------------------
    def _run(self, task_id: str, control: Control) -> None:
        t = self.task(task_id)
        plan, version = Plan.model_validate(t["plan"]), t["plan_version"]
        rows = {r["step_key"]: r for r in t["steps"]}
        scope: dict[str, Any] = {"vars": plan.vars}
        scope |= {k: r["output"] for k, r in rows.items() if r["status"] == "SUCCEEDED"}
        for step in plan.steps:
            row = rows[step.id]
            if row["status"] in ("SUCCEEDED", "SKIPPED"):
                continue
            if control.cancel.is_set():
                return self._cancelled(task_id)
            if control.pause.is_set():
                return self._go(task_id, "PAUSED", "user")
            if not self._ready(step, rows):
                self._step(row, status="SKIPPED", finished_at=now())
                continue
            outcome = self._run_step(task_id, version, plan, step, row, scope, control)
            if outcome == "waiting":
                return None
            if outcome == "cancelled":
                return self._cancelled(task_id)
            if outcome == "failed":
                for other in rows.values():
                    if other["status"] == "PENDING":
                        self._step(other, status="SKIPPED")
                return self._go(task_id, "FAILED", "executor", error=f"{row['title']}: {row['error']}", error_code="step_failed")
            scope[step.id] = row["output"]
        self._go(task_id, "VERIFYING", "verifier")
        final = self.steps(task_id, version)
        bad = [s for s in final if s["status"] == "SUCCEEDED" and not (s["verification"] or {}).get("ok")]
        if bad:
            return self._go(task_id, "FAILED", "verifier", error=f"{bad[0]['title']} could not be verified.", error_code="unverified")
        return self._go(task_id, "COMPLETED", "verifier", summary=verifier.summarize(final), error=None, error_code=None)

    @staticmethod
    def _ready(step: plans.Step, rows: dict[str, dict]) -> bool:
        def met(d: plans.Dep) -> bool:
            r = rows[d.step]
            return r["status"] == "SUCCEEDED" and (d.branch is None or (r["output"] or {}).get("result") == d.branch)

        if not step.depends_on:
            return True
        return (any if step.join == "any" else all)(met(d) for d in step.depends_on)

    def _run_step(self, task_id: str, version: int, plan: Plan, step: plans.Step, row: dict, scope: dict, control: Control) -> str:
        tool = REGISTRY[step.tool]
        ctx = ToolContext(self.s, task_id, step.id, cancel=control.cancel)
        attempt = 0
        while True:
            attempt += 1
            try:
                if d := self.s.policy.check_taint(tool, plans.tainted_args(plan, step.id)):
                    raise PolicyError(d)
                args = tool.input.model_validate(plans.resolve(step.args, scope))
                # Permissions may have changed since approval, so they are checked again now.
                decision = self.s.policy.evaluate(tool, tool.requirements(args, ctx))
                if decision.effect == "deny":
                    raise PolicyError(decision)
                late = tool.binds_preview and not row["preview"]
                if late and tool.preview:
                    self._step(row, preview=tool.preview(args, ctx).model_dump())
                needs_user = late or decision.effect == "confirm" or tool.name == "control.approval"
                if needs_user and not self._approved(task_id, step.id, version):
                    if tool.name == "control.approval":
                        self._step(row, preview=Preview(summary=args.message).model_dump())
                    with self.db.tx():
                        self._step(row, status="AWAITING_APPROVAL", policy=decision.dict())
                        self._go(task_id, "AWAITING_APPROVAL")
                    return "waiting"
                ctx.approved = Preview.model_validate(row["preview"]) if row["preview"] else None
                self._step(row, status="RUNNING", attempts=row["attempts"] + 1, started_at=now(), error=None)
                self.s.audit.record("executor", tool.name, self._resource(row, args), "started", task=task_id, step=step.id)
                if tool.risk in ("write", "destructive"):
                    with self._changes:
                        output = self._call(tool, lambda args=args: tool.run(args, ctx), ctx)
                else:
                    output = self._call(tool, lambda args=args: tool.run(args, ctx), ctx)
                self._step(row, status="VERIFYING", output=output.model_dump(mode="json"))
                checked = self._call(tool, lambda args=args, output=output: verifier.verify(tool, args, output, ctx), ctx)
                self._step(row, verification=checked.model_dump())
                if not checked.ok:
                    raise ToolError("Check failed: " + "; ".join(f"{c.name} ({c.detail})" if c.detail else c.name
                                                                  for c in checked.checks if not c.ok))
                self._step(row, status="SUCCEEDED", finished_at=now())
                self.s.audit.record("verifier", tool.name, self._resource(row, args), "ok", task=task_id, step=step.id)
                return "ok"
            except Cancelled:
                self._step(row, status="CANCELLED", finished_at=now(), error="Stopped before it finished.")
                self.s.audit.record("executor", tool.name, step.title, "cancelled", task=task_id, step=step.id)
                return "cancelled"
            except ValidationError as e:
                error: Exception = ToolError(e.errors()[0]["msg"])
            except Exception as e:
                error = e
                if not isinstance(e, ToolError | PolicyError | PlanError | OSError | TimeoutError):
                    log.exception("tool %s failed", tool.name)
            remedy = recovery.diagnose(tool, error if not isinstance(error, PlanError) else ToolError(str(error)), attempt)
            self.s.audit.record("recovery", tool.name, step.title, "retrying" if remedy.retry else remedy.code,
                                task=task_id, step=step.id, reason=remedy.message[:500], attempt=attempt)
            if remedy.retry and not control.cancel.wait(remedy.delay):
                continue
            self._step(row, status="FAILED", finished_at=now(), error=remedy.message)
            return "failed"

    @staticmethod
    def _resource(row: dict, args: Any) -> str:
        p = row["preview"]
        return p["summary"] if p else f"{row['title']}: {', '.join(f'{k}={v}' for k, v in args.model_dump(mode='json').items() if v)}"[:300]

    def _call(self, tool: Tool, fn, ctx: ToolContext, limit: float | None = None):
        """Run a tool with a time limit. On timeout the tool is told to stop and its result is discarded."""
        box: dict[str, Any] = {}

        def target() -> None:
            try:
                box["value"] = fn()
            except BaseException as e:
                box["error"] = e
            finally:
                self.db.close()

        thread = threading.Thread(target=target, daemon=True, name=f"tool-{tool.name}")
        thread.start()
        deadline = time.monotonic() + (limit or tool.timeout)
        while thread.is_alive():
            thread.join(0.05)
            if ctx.cancel.is_set():
                thread.join(5)  # tools stop at their next safe point
                if "value" in box:
                    return box["value"]
                raise Cancelled()
            if time.monotonic() > deadline:
                ctx.cancel = threading.Event()  # this step only; the task's own control is untouched
                ctx.cancel.set()
                thread.join(5)
                raise TimeoutError(tool.name)
        if "error" in box:
            raise box["error"]
        return box["value"]

    # user controls ----------------------------------------------------------------
    def _cancelled(self, task_id: str) -> None:
        if self._closing:
            return  # left as EXECUTING, so the next start recovers it
        try:
            self._go(task_id, "CANCELLED", "user")
        except InvalidTransition:
            pass

    def cancel(self, task_id: str) -> dict:
        t = self.task(task_id)
        if t["status"] in ("COMPLETED", "FAILED", "CANCELLED"):
            raise Conflict("This task has already ended.")
        control = self._controls.get(task_id)
        busy = control and not control.finished.is_set()
        if busy:
            control.cancel.set()
            # Planning may be inside a slow model call, so the task is closed without waiting for it.
            if t["status"] in ("CREATED", "PLANNING"):
                self._cancelled(task_id)
            control.finished.wait(8)
        else:
            self._cancelled(task_id)
        return self.task(task_id)

    def pause(self, task_id: str) -> dict:
        control = self._controls.get(task_id)
        if self.task(task_id)["status"] != "EXECUTING" or not control:
            raise Conflict("Only a running task can be paused.")
        control.pause.set()
        return self.task(task_id)

    def resume(self, task_id: str) -> dict:
        self._settle(task_id)
        t = self.task(task_id)
        if t["status"] != "PAUSED":
            raise Conflict("This task is not paused.")
        if self.s.setting("halted"):
            raise Conflict("Emergency stop is active. Resume IntentOS first.")
        for s in t["steps"]:
            if s["status"] in ("RUNNING", "VERIFYING"):
                self._step(s, status="PENDING")
        self._go(task_id, "EXECUTING", "user")
        self._submit(task_id, self._run)
        return self.task(task_id)

    def retry(self, task_id: str) -> dict:
        """Run failed steps again. Finished steps are kept."""
        self._settle(task_id)
        t = self.task(task_id)
        if t["status"] not in ("FAILED", "CANCELLED"):
            raise Conflict("Only a failed or cancelled task can be retried.")
        if self.s.setting("halted"):
            raise Conflict("Emergency stop is active. Resume IntentOS first.")
        if not t["approved_hash"]:
            self._submit(task_id, self._plan, Plan.model_validate(t["plan"]) if t["plan"] else None, False)
            return self.wait(task_id, 0.2)
        for s in t["steps"]:
            if s["status"] != "SUCCEEDED":
                self._step(s, status="PENDING", error=None, output=None, verification=None, finished_at=None)
        self._go(task_id, "EXECUTING", "user", error=None, error_code=None)
        self._submit(task_id, self._run)
        return self.task(task_id)

    def undo(self, task_id: str) -> dict:
        """Reverse a task's file changes, newest first. Anything changed since then is left alone."""
        t = self.task(task_id)
        if t["status"] in ("EXECUTING", "VERIFYING", "PLANNING"):
            raise Conflict("Stop the task before undoing it.")
        restored, problems = 0, []
        with self._changes:
            for op in self.db.all("SELECT * FROM file_ops WHERE task_id=? AND status='done' ORDER BY id DESC", (task_id,)):
                dst = Path(op["dst"])
                try:
                    if op["op"] in ("move", "trash"):
                        src = Path(op["src"])
                        if not dst.exists():
                            raise OSError("it is no longer where IntentOS put it")
                        if not self.s.policy.allows_path(src, "write"):
                            raise OSError(f"write access to {src.parent} was removed")
                        src.parent.mkdir(parents=True, exist_ok=True)
                        _move(dst, unique(src))
                    elif op["op"] == "create":
                        if dst.exists():
                            bin_ = self.s.config.trash_dir / f"undo-{task_id}"
                            bin_.mkdir(parents=True, exist_ok=True)
                            _move(dst, unique(bin_ / dst.name))
                    elif dst.is_dir():
                        if any(os.scandir(dst)):
                            raise OSError("the folder now holds other files")
                        dst.rmdir()
                    self.db.execute("UPDATE file_ops SET status='undone' WHERE id=?", (op["id"],))
                    restored += 1
                except (OSError, ToolError) as e:
                    problems.append(f"{dst.name}: {e}")
        self.s.audit.record("user", "task.undone", task_id, "ok" if not problems else "partial", restored=restored, problems=problems[:20])
        self.s.events.publish("task.updated", task_id=task_id, status=t["status"])
        return {"restored": restored, "problems": problems}

    def emergency_stop(self) -> int:
        self.db.set_setting("halted", True)
        self.s.audit.record("user", "system.emergency_stop", "", "ok")
        self.s.events.publish("system.halted", halted=True)
        active = self.db.all(f"SELECT id FROM tasks WHERE status IN ({','.join('?' * len(ACTIVE))})", ACTIVE)
        for c in list(self._controls.values()):
            c.cancel.set()
        for r in active:
            try:
                self.cancel(r["id"])
            except (Conflict, KeyError):
                pass
        return len(active)

    # lifecycle ----------------------------------------------------------------------
    def recover(self) -> list[dict]:
        """After a restart, continue interrupted tasks when that is safe, otherwise ask."""
        out = []
        for r in self.db.all("SELECT id, status FROM tasks WHERE status IN ('CREATED','PLANNING','EXECUTING','VERIFYING','RECOVERED')"):
            tid = r["id"]
            if r["status"] in ("CREATED", "PLANNING"):
                self._go(tid, "FAILED", "recovery", error="IntentOS closed before the plan was ready.", error_code="interrupted")
                continue
            if r["status"] != "RECOVERED":
                self._go(tid, "RECOVERED", "recovery")
            unsure = []
            for s in self.steps(tid):
                if s["status"] in ("RUNNING", "VERIFYING", "CANCELLED"):
                    if not REGISTRY[s["tool_name"]].idempotent:
                        unsure.append(s["title"])
                    self._step(s, status="PENDING")
            if unsure or self.s.setting("halted"):
                self._go(tid, "PAUSED", "recovery", error=f"IntentOS closed during “{unsure[0]}”. It may have happened already. "
                         "Resume to run it again, or cancel." if unsure else None)
                out.append({"task_id": tid, "action": "paused"})
            else:
                self._go(tid, "EXECUTING", "recovery")
                self._submit(tid, self._run)
                out.append({"task_id": tid, "action": "resumed"})
        return out

    def shutdown(self) -> None:
        """Stop workers and child processes. Unfinished tasks stay recoverable."""
        with self._lock:
            self._closing = True
        running = [c for c in self._controls.values() if not c.finished.is_set()]
        for c in running:
            c.cancel.set()
        for c in running:
            c.finished.wait(6)
        self._pool.shutdown(wait=False, cancel_futures=True)
