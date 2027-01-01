"""The contract every tool implements, and the context it runs in."""

from __future__ import annotations

import os
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict

from backend.database.db import now
from backend.policies import paths
from backend.policies.engine import PolicyError, Requirement

if TYPE_CHECKING:
    from backend.services import Services


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolError(Exception):
    """A failure with a message written for the user. `transient` failures may be retried."""

    def __init__(self, message: str, transient: bool = False):
        super().__init__(message)
        self.transient = transient


class NothingToDo(ToolError):
    """The step's input is empty, for example because a search matched no files."""


class Cancelled(Exception):
    pass


class Check(Model):
    name: str
    ok: bool
    detail: str = ""


class Verification(Model):
    ok: bool
    checks: list[Check]

    @classmethod
    def of(cls, *checks: tuple[str, bool] | tuple[str, bool, str]) -> Verification:
        built = [Check(name=c[0], ok=bool(c[1]), detail=c[2] if len(c) > 2 else "") for c in checks]
        return cls(ok=all(c.ok for c in built), checks=built)


class Change(Model):
    op: Literal["move", "copy", "create", "trash", "open", "run", "draft", "schedule"]
    source: str | None = None
    target: str | None = None
    detail: str = ""


class Preview(Model):
    summary: str
    changes: list[Change] = []


@dataclass
class ToolContext:
    services: Services
    task_id: str = ""
    step_key: str = ""
    cancel: threading.Event = field(default_factory=threading.Event)
    approved: Preview | None = None
    dry_run: bool = False

    @property
    def config(self):
        return self.services.config

    @property
    def db(self):
        return self.services.db

    def check(self) -> None:
        if self.cancel.is_set():
            raise Cancelled()

    def emit(self, type_: str, **data: Any) -> None:
        if not self.dry_run:
            self.services.events.publish(type_, task_id=self.task_id, step=self.step_key, **data)

    def resolve(self, raw: str | Path) -> Path:
        """Turn 'Downloads', '~/x' or an absolute path into a canonical path."""
        text = str(raw).strip().strip('"')
        paths.check_syntax(text)
        first, _, rest = text.replace("\\", "/").partition("/") if not Path(text).is_absolute() else (text, "", "")
        known = self.config.known_folders()
        if first.lower() in known:
            return paths.canonical(known[first.lower()] / rest)
        if first == "~":
            head, _, tail = rest.partition("/")
            if head.lower() in known:
                return paths.canonical(known[head.lower()] / tail)
            return paths.canonical(self.config.home / rest)
        if not Path(text).is_absolute():
            for g in self.services.policy.grants("folder"):
                if Path(g["resource"]).name.lower() == first.lower():
                    return paths.canonical(Path(g["resource"]) / rest)
            raise ToolError(f"'{text}' is not a folder I know. Use a full path, or grant access to it first.")
        return paths.canonical(text)

    def require(self, path: Path, capability: str) -> None:
        """Re-check one path immediately before touching it."""
        decision = self.services.policy.check_path(path, capability)
        if decision.effect == "deny":
            raise PolicyError(decision)


class Journal:
    """Write-ahead record of file changes, used for undo and for recovery after a crash."""

    def __init__(self, ctx: ToolContext):
        self.ctx, self.db = ctx, ctx.db

    def _begin(self, op: str, src: Path | None, dst: Path, digest: str | None = None) -> int:
        cur = self.db.execute(
            "INSERT INTO file_ops(task_id,step_id,op,src,dst,digest,status,created_at) VALUES(?,?,?,?,?,?,'pending',?)",
            (self.ctx.task_id, self.ctx.step_key, op, str(src) if src else None, str(dst), digest, now()),
        )
        return int(cur.lastrowid or 0)

    def _finish(self, op_id: int, status: str) -> None:
        self.db.execute("UPDATE file_ops SET status=? WHERE id=?", (status, op_id))

    def _apply(self, op: str, src: Path | None, dst: Path, action: Callable[[], Any]) -> None:
        self.ctx.check()
        op_id = self._begin(op, src, dst)
        try:
            action()
        except BaseException:
            self._finish(op_id, "failed")
            raise
        self._finish(op_id, "done")

    def mkdir(self, folder: Path) -> None:
        missing = []
        while not folder.exists():
            missing.append(folder)
            folder = folder.parent
        for f in reversed(missing):
            self.ctx.require(f, "write")
            self._apply("mkdir", None, f, lambda f=f: f.mkdir(exist_ok=True))

    def move(self, src: Path, dst: Path) -> Path:
        self.ctx.require(src, "write")
        self.ctx.require(dst, "write")
        self.mkdir(dst.parent)
        dst = unique(dst)
        self._apply("move", src, dst, lambda: _move(src, dst))
        return dst

    def trash(self, src: Path) -> Path:
        self.ctx.require(src, "delete")
        bin_ = self.ctx.config.trash_dir / (self.ctx.task_id or "manual")
        bin_.mkdir(parents=True, exist_ok=True)
        dst = unique(bin_ / src.name)
        self._apply("trash", src, dst, lambda: _move(src, dst))
        return dst

    def create(self, dst: Path, writer: Callable[[Path], Any]) -> Path:
        self.ctx.require(dst, "write")
        self.mkdir(dst.parent)
        dst = unique(dst)
        self._apply("create", None, dst, lambda: writer(dst))
        return dst

    def done(self, op: str, src: str) -> dict | None:
        """A change this step already made before an interruption. Settles half-recorded ones."""
        row = self.db.one(
            "SELECT * FROM file_ops WHERE task_id=? AND step_id=? AND op=? AND src=? AND status IN ('pending','done') "
            "ORDER BY id DESC LIMIT 1",
            (self.ctx.task_id, self.ctx.step_key, op, src),
        )
        if not row:
            return None
        happened = os.path.exists(row["dst"]) and not os.path.exists(src)
        if row["status"] == "pending":
            self._finish(row["id"], "done" if happened else "failed")
        return row if happened else None


def _move(src: Path, dst: Path) -> None:
    if os.path.lexists(dst):
        raise ToolError(f"{dst.name} already exists.")
    try:
        os.rename(src, dst)
    except OSError as e:
        if e.errno != 18 and getattr(e, "winerror", None) != 17:  # different drive
            raise
        shutil.move(str(src), str(dst))


def unique(path: Path) -> Path:
    """Never overwrite: 'a.txt' becomes 'a (1).txt'."""
    if not os.path.lexists(path):
        return path
    for i in range(1, 10_000):
        candidate = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not os.path.lexists(candidate):
            return candidate
    raise ToolError(f"Too many files named {path.name}.")


Risk = Literal["read", "write", "destructive", "external", "execute"]


@dataclass
class Tool:
    name: str
    title: str
    description: str
    input: type[BaseModel]
    output: type[BaseModel]
    risk: Risk
    run: Callable[[Any, ToolContext], BaseModel]
    verify: Callable[[Any, Any, ToolContext], Verification]
    requirements: Callable[[Any, ToolContext], list[Requirement]] = lambda a, c: []
    preview: Callable[[Any, ToolContext], Preview] | None = None
    timeout: float = 60
    idempotent: bool = True
    confirm: str | None = None
    # The preview must be concrete and approved before the step may run.
    binds_preview: bool = False
    # Safe to execute while planning, so later steps can be previewed with real values.
    dry_runnable: bool = False
    untrusted_output: bool = False
    # Input fields that may hold untrusted text, and output fields that never do.
    untrusted_ok: frozenset[str] = frozenset()
    trusted_fields: frozenset[str] = frozenset({"path", "paths", "pages", "exit_code"})

    def describe(self) -> dict:
        return {
            "name": self.name, "title": self.title, "description": self.description, "risk": self.risk,
            "input_schema": self.input.model_json_schema(), "output_schema": self.output.model_json_schema(),
            "timeout": self.timeout, "idempotent": self.idempotent, "requires_confirmation": self.confirm,
            "untrusted_output": self.untrusted_output,
        }


def folder(path: Path | str, capability: str) -> Requirement:
    return Requirement("folder", str(path), capability)


def wait_until(predicate: Callable[[], bool], ctx: ToolContext, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        ctx.check()
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()
