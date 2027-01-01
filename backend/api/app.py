"""HTTP API for the desktop application."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import queue
import re
import shutil
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Body, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from backend import __version__
from backend.agents.providers import ProviderError, load_provider
from backend.api.security import LocalGuard
from backend.config import DEFAULT_SETTINGS
from backend.database.db import dumps, iso, now, parse_iso
from backend.execution.engine import Conflict
from backend.execution.plan import PlanError
from backend.execution.state import InvalidTransition
from backend.execution.templates import TEMPLATES
from backend.execution.workflows import Graph, WorkflowFile
from backend.integrations.catalogue import catalogue
from backend.policies.engine import PolicyError
from backend.policies.paths import canonical
from backend.services import Services
from backend.tools.base import ToolContext, ToolError
from backend.tools.registry import REGISTRY


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TaskIn(In):
    prompt: str = Field(min_length=1, max_length=4000)
    attachments: list[str] = Field([], max_length=20)


class ApproveIn(In):
    hash: str
    confirmed_steps: list[str] = []


class WorkflowIn(In):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field("", max_length=1000)
    graph: Graph


class RunIn(In):
    params: dict[str, Any] = {}


class ScheduleIn(In):
    workflow_id: str
    schedule: str
    timezone: str
    unattended: bool = False


class SchedulePatch(In):
    enabled: bool | None = None
    unattended: bool | None = None


class GrantIn(In):
    resource_type: Literal["folder", "application", "command", "domain", "clipboard"]
    resource: str
    capability: str
    scope: Literal["persistent", "session"] = "persistent"


class AppIn(In):
    name: str = Field(min_length=1, max_length=80)
    path: str
    args: list[str] = []


class CommandIn(In):
    name: str = Field(min_length=1, max_length=80)
    argv: list[str] = Field(min_length=1, max_length=50)
    cwd: str
    timeout: int = Field(300, ge=1, le=3600)


class WorkspaceIn(In):
    name: str = Field(min_length=1, max_length=80)
    app_ids: list[str] = Field(min_length=1)


class IndexIn(In):
    folder: str


class SearchIn(In):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(12, ge=1, le=50)
    extension: str | None = None
    folder: str | None = None


class MemoryIn(In):
    content: str = Field(min_length=1, max_length=1000)
    days: int | None = Field(None, ge=1, le=3650, description="Delete after this many days. Omit to keep.")


class SettingsIn(In):
    read_only: bool | None = None
    onboarded: bool | None = None
    auto_run_read_only_plans: bool | None = None
    provider: Literal["none", "groq", "ollama", "custom"] | None = None
    groq_model: str | None = None
    whisper_model: str | None = None
    ollama_model: str | None = None
    ollama_base_url: str | None = None
    ollama_embed_model: str | None = None
    custom_model: str | None = None
    custom_base_url: str | None = None
    embedder: Literal["local", "ollama"] | None = None
    send_documents_to_cloud: bool | None = None
    timezone: str | None = None
    name: str | None = Field(None, max_length=80)


class KeyIn(In):
    provider: Literal["groq", "custom"]
    key: str = Field(min_length=8, max_length=500)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "item"


def create_app(services: Services, token: str, dev_origins: set[str] | None = None) -> FastAPI:
    s = services

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await run_in_threadpool(s.start)
        yield
        await run_in_threadpool(s.stop)

    app = FastAPI(title="IntentOS local API", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    origins = {"tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"} | (dev_origins or set())
    app.add_middleware(LocalGuard, token=token, extra_origins=dev_origins)
    app.add_middleware(CORSMiddleware, allow_origins=sorted(origins), allow_methods=["*"], allow_headers=["authorization", "content-type", "last-event-id"])

    def problem(status: int):
        def handle(_: Request, e: Exception) -> JSONResponse:
            return JSONResponse({"detail": str(e)}, status)

        return handle

    for cls, status in ((Conflict, 409), (InvalidTransition, 409), (PolicyError, 403), (ProviderError, 502), (PlanError, 422), (ToolError, 422), (ValueError, 422)):
        app.add_exception_handler(cls, problem(status))

    @app.exception_handler(KeyError)
    async def missing(_: Request, e: KeyError) -> JSONResponse:
        return JSONResponse({"detail": "Not found."}, 404)

    api = "/api/v1"

    # tasks ------------------------------------------------------------------
    @app.post(f"{api}/tasks", status_code=201)
    def create_task(body: TaskIn) -> dict:
        return s.engine.task(s.engine.submit(body.prompt.strip(), body.attachments))

    @app.get(f"{api}/tasks")
    def list_tasks(q: str = "", status: str | None = None, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)) -> list[dict]:
        return s.engine.list(q, status, limit, offset)

    @app.get(f"{api}/tasks/{{task_id}}")
    def get_task(task_id: str) -> dict:
        return s.engine.task(task_id)

    @app.post(f"{api}/tasks/{{task_id}}/approve")
    def approve(task_id: str, body: ApproveIn) -> dict:
        return s.engine.approve(task_id, body.hash, body.confirmed_steps)

    @app.post(f"{api}/tasks/{{task_id}}/{{action}}")
    def task_action(task_id: str, action: Literal["cancel", "retry", "pause", "resume", "refresh", "undo"]) -> dict:
        return getattr(s.engine, action)(task_id)

    # workflows ----------------------------------------------------------------
    @app.get(f"{api}/workflows")
    def workflows() -> list[dict]:
        return s.workflows.list()

    @app.post(f"{api}/workflows", status_code=201)
    def create_workflow(body: WorkflowIn) -> dict:
        return s.workflows.save(body.name.strip(), body.graph, body.description)

    @app.post(f"{api}/workflows/import", status_code=201)
    def import_workflow(body: WorkflowFile) -> dict:
        return s.workflows.import_(body)

    @app.get(f"{api}/workflows/{{wid}}")
    def workflow(wid: str) -> dict:
        return s.workflows.get(wid)

    @app.put(f"{api}/workflows/{{wid}}")
    def update_workflow(wid: str, body: WorkflowIn) -> dict:
        return s.workflows.save(body.name.strip(), body.graph, body.description, wid)

    @app.delete(f"{api}/workflows/{{wid}}", status_code=204)
    def delete_workflow(wid: str) -> None:
        s.workflows.delete(wid)

    @app.get(f"{api}/workflows/{{wid}}/export")
    def export_workflow(wid: str) -> dict:
        return s.workflows.export(wid)

    @app.get(f"{api}/workflows/{{wid}}/versions/{{version}}")
    def workflow_version(wid: str, version: int) -> dict:
        return s.workflows.version(wid, version)

    @app.post(f"{api}/workflows/{{wid}}/run", status_code=201)
    def run_workflow(wid: str, body: RunIn = Body(default=RunIn())) -> dict:
        return s.engine.task(s.workflows.run(wid, body.params))

    @app.get(f"{api}/templates")
    def templates() -> list[dict]:
        return TEMPLATES

    # schedules, reminders, calendar ---------------------------------------------
    @app.get(f"{api}/schedules")
    def schedules() -> list[dict]:
        return s.scheduler.list()

    @app.post(f"{api}/schedules", status_code=201)
    def add_schedule(body: ScheduleIn) -> dict:
        return s.scheduler.add(body.workflow_id, body.schedule, body.timezone, body.unattended)

    @app.patch(f"{api}/schedules/{{sid}}")
    def patch_schedule(sid: str, body: SchedulePatch) -> dict:
        return s.scheduler.update(sid, body.enabled, body.unattended)

    @app.delete(f"{api}/schedules/{{sid}}", status_code=204)
    def delete_schedule(sid: str) -> None:
        s.scheduler.delete(sid)

    @app.get(f"{api}/reminders")
    def reminders() -> list[dict]:
        return s.db.all("SELECT * FROM reminders WHERE status<>'dismissed' ORDER BY due_at")

    @app.delete(f"{api}/reminders/{{rid}}", status_code=204)
    def dismiss(rid: str) -> None:
        s.db.execute("UPDATE reminders SET status='dismissed' WHERE id=?", (rid,))

    @app.get(f"{api}/calendar")
    def calendar() -> list[dict]:
        return s.db.all("SELECT * FROM calendar_events WHERE ends_at>=? ORDER BY starts_at LIMIT 200", (now(),))

    @app.delete(f"{api}/calendar/{{eid}}", status_code=204)
    def delete_event(eid: str) -> None:
        s.db.execute("DELETE FROM calendar_events WHERE id=?", (eid,))

    @app.get(f"{api}/calendar/export.ics", response_class=PlainTextResponse)
    def export_ics() -> PlainTextResponse:
        def esc(t: str) -> str:
            return t.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

        def stamp(t: str) -> str:
            return parse_iso(t).strftime("%Y%m%dT%H%M%SZ")

        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//IntentOS//EN"]
        for e in s.db.all("SELECT * FROM calendar_events ORDER BY starts_at"):
            lines += ["BEGIN:VEVENT", f"UID:{e['id']}@intentos", f"DTSTAMP:{stamp(now())}", f"DTSTART:{stamp(e['starts_at'])}",
                      f"DTEND:{stamp(e['ends_at'])}", f"SUMMARY:{esc(e['title'])}", f"LOCATION:{esc(e['location'])}",
                      f"DESCRIPTION:{esc(e['notes'])}", "END:VEVENT"]
        return PlainTextResponse("\r\n".join([*lines, "END:VCALENDAR", ""]), media_type="text/calendar")

    # documents ------------------------------------------------------------------
    @app.get(f"{api}/documents")
    def documents() -> dict:
        rows = s.db.all("SELECT id,path,metadata,size,flagged,indexed_at FROM documents ORDER BY indexed_at DESC LIMIT 1000")
        for r in rows:
            r["metadata"] = json.loads(r["metadata"])
        return {"documents": rows, "duplicates": s.index.duplicates()}

    @app.post(f"{api}/documents/index", status_code=201)
    def index(body: IndexIn) -> dict:
        from backend.execution.plan import Plan, Step

        step = Step(id="index", tool="documents.index", title=f"Index {Path(body.folder).name or body.folder}", args={"folder": body.folder})
        return s.engine.task(s.engine.submit(f"Index {body.folder}", plan=Plan(goal="Index a folder", steps=[step], planner="offline")))

    @app.delete(f"{api}/documents/{{doc_id}}", status_code=204)
    def forget_document(doc_id: int) -> None:
        s.db.execute("DELETE FROM documents WHERE id=?", (doc_id,))
        s.index._cache = None
        s.audit.record("user", "document.forgotten", str(doc_id))

    @app.post(f"{api}/search")
    def search(body: SearchIn) -> list[dict]:
        hits = s.index.search(body.query, body.limit, body.extension, body.folder)
        return [h for h in hits if s.policy.allows_path(h["path"], "read")]

    # permissions -----------------------------------------------------------------
    @app.get(f"{api}/permissions")
    def permissions() -> dict:
        apps, commands, spaces = (s.db.all(f"SELECT * FROM {t} ORDER BY name") for t in ("applications", "dev_commands", "workspaces"))
        for r in apps:
            r["args"] = json.loads(r["args"])
        for r in commands:
            r["argv"] = json.loads(r["argv"])
        for r in spaces:
            r["app_ids"] = json.loads(r["app_ids"])
        return {"grants": s.policy.grants(), "applications": apps, "commands": commands, "workspaces": spaces,
                "known_folders": {n.capitalize(): str(canonical(p)) for n, p in s.config.known_folders().items() if p.is_dir()}}

    def granted(body: GrantIn) -> dict:
        row = s.policy.grant(body.resource_type, body.resource, body.capability, body.scope)
        s.audit.record("user", "permission.granted", f"{row['resource_type']}:{row['resource']}", "ok", capability=row["capability"], scope=row["scope"])
        s.events.publish("permissions.updated")
        return row

    @app.post(f"{api}/permissions", status_code=201)
    def grant(body: GrantIn) -> dict:
        return granted(body)

    @app.delete(f"{api}/permissions/{{pid}}", status_code=204)
    def revoke(pid: int) -> None:
        if not (row := s.policy.revoke(pid)):
            raise KeyError(pid)
        if row["resource_type"] == "folder":
            s.index.remove_outside(lambda p: s.policy.allows_path(p, "read"))
        s.audit.record("user", "permission.revoked", f"{row['resource_type']}:{row['resource']}", "ok", capability=row["capability"])
        s.events.publish("permissions.updated")

    def new_id(table: str, name: str) -> str:
        base = candidate = slug(name)
        n = 2
        while s.db.one(f"SELECT 1 FROM {table} WHERE id=?", (candidate,)):
            candidate, n = f"{base}-{n}", n + 1
        return candidate

    @app.post(f"{api}/applications", status_code=201)
    def add_application(body: AppIn) -> dict:
        p = Path(body.path)
        if not p.is_absolute() or not p.exists():
            raise ValueError(f"{body.path} was not found. Choose the program file itself.")
        aid = new_id("applications", body.name)
        s.db.execute("INSERT INTO applications VALUES(?,?,?,?)", (aid, body.name, str(p), dumps(body.args)))
        granted(GrantIn(resource_type="application", resource=aid, capability="open"))
        return {"id": aid}

    @app.post(f"{api}/commands", status_code=201)
    def add_command(body: CommandIn) -> dict:
        program = shutil.which(body.argv[0])
        if not program:
            raise ValueError(f"The program '{body.argv[0]}' was not found on this computer.")
        if not Path(body.cwd).is_absolute() or not Path(body.cwd).is_dir():
            raise ValueError(f"The folder {body.cwd} does not exist.")
        cid = new_id("dev_commands", body.name)
        s.db.execute("INSERT INTO dev_commands VALUES(?,?,?,?,?)", (cid, body.name, dumps([program, *body.argv[1:]]), body.cwd, body.timeout))
        granted(GrantIn(resource_type="command", resource=cid, capability="run"))
        return {"id": cid}

    @app.post(f"{api}/workspaces", status_code=201)
    def add_workspace(body: WorkspaceIn) -> dict:
        known = {r["id"] for r in s.db.all("SELECT id FROM applications")}
        if set(body.app_ids) - known:
            raise ValueError("A workspace can only contain approved applications.")
        wid = new_id("workspaces", body.name)
        s.db.execute("INSERT INTO workspaces VALUES(?,?,?)", (wid, body.name, dumps(body.app_ids)))
        return {"id": wid}

    @app.delete(f"{api}/allowlist/{{kind}}/{{item}}", status_code=204)
    def remove_item(kind: Literal["applications", "commands", "workspaces"], item: str) -> None:
        table = {"applications": "applications", "commands": "dev_commands", "workspaces": "workspaces"}[kind]
        s.db.execute(f"DELETE FROM {table} WHERE id=?", (item,))
        if kind != "workspaces":
            s.db.execute("DELETE FROM permissions WHERE resource_type=? AND resource=?", (kind[:-1], item))
        s.audit.record("user", f"{kind[:-1]}.removed", item)
        s.events.publish("permissions.updated")

    # memory ------------------------------------------------------------------------
    @app.get(f"{api}/memory")
    def memories() -> list[dict]:
        return s.db.all("SELECT * FROM memory_entries ORDER BY id DESC")

    @app.post(f"{api}/memory", status_code=201)
    def remember(body: MemoryIn) -> dict:
        from datetime import UTC, datetime, timedelta

        expires = iso(datetime.now(UTC) + timedelta(days=body.days)) if body.days else None
        cur = s.db.execute("INSERT INTO memory_entries(content,source,retention,created_at,expires_at) VALUES(?,?,?,?,?)",
                           (body.content, "user", f"{body.days} days" if body.days else "until_deleted", now(), expires))
        return s.db.one("SELECT * FROM memory_entries WHERE id=?", (cur.lastrowid,)) or {}

    @app.delete(f"{api}/memory", status_code=204)
    def forget_all() -> None:
        s.db.execute("DELETE FROM memory_entries")
        s.audit.record("user", "memory.cleared")

    @app.delete(f"{api}/memory/{{mid}}", status_code=204)
    def forget(mid: int) -> None:
        s.db.execute("DELETE FROM memory_entries WHERE id=?", (mid,))
        s.audit.record("user", "memory.deleted", str(mid))

    # settings and providers -----------------------------------------------------------
    def settings_view() -> dict:
        out = {k: s.setting(k) for k in DEFAULT_SETTINGS}
        out["name"] = (s.db.one("SELECT name FROM profiles") or {}).get("name", "")
        out["has_groq_key"] = bool(s.secrets.get("groq_api_key"))
        out["has_custom_key"] = bool(s.secrets.get("custom_api_key"))
        out["keys_persist"] = s.secrets.persistent
        return out

    @app.get(f"{api}/settings")
    def settings() -> dict:
        return settings_view()

    @app.patch(f"{api}/settings")
    def patch_settings(body: SettingsIn) -> dict:
        changes = body.model_dump(exclude_none=True)
        if (tz := changes.get("timezone")):
            from zoneinfo import ZoneInfo

            try:
                ZoneInfo(tz)
            except Exception as e:
                raise ValueError(f"'{tz}' is not a known time zone.") from e
        for key in ("ollama_base_url", "custom_base_url"):
            if (url := changes.get(key)) and not re.match(r"^https?://", url):
                raise ValueError("The address must start with http:// or https://.")
        if (url := changes.get("custom_base_url")) and url.startswith("http://") and not re.match(r"^http://(127\.0\.0\.1|localhost)[:/]", url + "/"):
            raise ValueError("Use https for a provider that is not on this computer, so your key is not sent in the clear.")
        name = changes.pop("name", None)
        with s.db.tx():
            if name is not None:
                s.db.execute("UPDATE profiles SET name=?", (name,))
            for k, v in changes.items():
                s.db.set_setting(k, v)
            s.audit.record("user", "settings.changed", ", ".join(changes) or "name", "ok", **changes)
        s.events.publish("settings.updated")
        return settings_view()

    @app.put(f"{api}/settings/key")
    def set_key(body: KeyIn) -> dict:
        persisted = s.secrets.set(f"{body.provider}_api_key", body.key.strip())
        s.audit.record("user", "secret.stored", body.provider, "ok", persisted=persisted)
        return {"stored": True, "persisted": persisted}

    @app.delete(f"{api}/settings/key/{{provider}}", status_code=204)
    def delete_key(provider: Literal["groq", "custom"]) -> None:
        s.secrets.delete(f"{provider}_api_key")
        s.audit.record("user", "secret.deleted", provider)

    @app.post(f"{api}/settings/test")
    def test_provider() -> dict:
        p = load_provider(s.db, s.secrets)
        if not p:
            raise ValueError("Choose a provider and save its key first.")
        models = p.models()
        return {"provider": p.name, "model": p.model, "available": p.model in models or any(m.split(":")[0] == p.model for m in models), "models": models}

    @app.post(f"{api}/voice/transcribe")
    async def transcribe(file: UploadFile = File()) -> dict:
        audio = await file.read(25_000_001)
        if len(audio) > 25_000_000:
            raise ValueError("The recording is too long.")
        p = s.provider()
        if not p:
            raise ValueError("Voice input needs Groq. Add a key in AI settings.")
        text = await run_in_threadpool(p.transcribe, audio, "speech.webm", file.content_type or "audio/webm")
        return {"text": text}

    # notes and drafts ---------------------------------------------------------------------
    @app.get(f"{api}/notes/{{name}}")
    def note(name: str) -> dict:
        p = s.config.notes_dir / f"{name}.md"
        if p.parent.resolve() != p.resolve().parent or not p.is_file():
            raise KeyError(name)
        return {"name": name, "content": p.read_text("utf-8")}

    @app.get(f"{api}/notes")
    def notes() -> list[dict]:
        from backend.tools.desktop import Empty, list_notes

        return list_notes(Empty(), ToolContext(s)).notes

    @app.post(f"{api}/drafts/open")
    def open_draft(path: str = Body(embed=True)) -> dict:
        p = Path(path).resolve()
        if p.parent != s.config.drafts_dir.resolve() or p.suffix != ".eml" or not p.is_file():
            raise KeyError(path)
        if sys.platform == "win32":
            os.startfile(p)  # type: ignore[attr-defined]
        else:
            import subprocess

            opener = shutil.which("open" if sys.platform == "darwin" else "xdg-open")
            if not opener:
                raise ToolError("No mail app is set up on this computer.")
            subprocess.Popen([opener, str(p)], start_new_session=True)
        s.audit.record("user", "draft.opened", p.name)
        return {"opened": True}

    # audit, tools, system --------------------------------------------------------------------
    @app.get(f"{api}/audit")
    def audit(q: str = "", before: int | None = None, limit: int = Query(100, ge=1, le=500)) -> list[dict]:
        rows = s.db.all("SELECT * FROM audit_logs WHERE seq<? AND (action LIKE ? OR resource LIKE ? OR actor LIKE ? OR result LIKE ?) ORDER BY seq DESC LIMIT ?",
                        (before or 2**62, *[f"%{q}%"] * 4, limit))
        for r in rows:
            r["details"] = json.loads(r["details"])
        return rows

    @app.get(f"{api}/audit/verify")
    def verify_audit() -> dict:
        return s.audit.verify()

    @app.get(f"{api}/tools")
    def tools() -> list[dict]:
        return [t.describe() for t in REGISTRY.values()]

    @app.get(f"{api}/integrations")
    def integrations() -> list[dict]:
        return catalogue(s)

    @app.post(f"{api}/system/stop")
    def emergency_stop() -> dict:
        return {"stopped": s.engine.emergency_stop()}

    @app.post(f"{api}/system/resume")
    def resume_system() -> dict:
        s.db.set_setting("halted", False)
        s.audit.record("user", "system.resumed")
        s.events.publish("system.halted", halted=False)
        return {"halted": False}

    @app.get(f"{api}/system")
    def system() -> dict:
        disk = shutil.disk_usage(s.config.data_dir)
        recovery = sum(f.stat().st_size for f in s.config.trash_dir.rglob("*") if f.is_file())
        return {"version": __version__, "platform": platform.platform(), "python": platform.python_version(), "pid": os.getpid(),
                "data_dir": str(s.config.data_dir), "database_bytes": sum(f.stat().st_size for f in s.config.data_dir.glob("intentos.db*")), "recovery_bytes": recovery,
                "disk_free_bytes": disk.free, "schema_version": s.db.conn.execute("PRAGMA user_version").fetchone()[0],
                "integrity": s.db.conn.execute("PRAGMA quick_check").fetchone()[0], "credential_store": s.secrets.backend,
                "keys_persist": s.secrets.persistent, "audit": s.audit.verify(), "embedder": s.index.embedder().name,
                "counts": {t: s.db.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("tasks", "workflows", "documents", "chunks", "audit_logs")}}

    @app.get(f"{api}/system/log", response_class=PlainTextResponse)
    def read_log() -> str:
        f = s.config.logs_dir / "backend.log"
        return "\n".join(f.read_text("utf-8", "replace").splitlines()[-300:]) if f.exists() else ""

    # events ------------------------------------------------------------------------------------
    @app.get(f"{api}/events")
    async def events(request: Request, last_event_id: str | None = Header(None)) -> StreamingResponse:
        try:
            after = int(last_event_id) if last_event_id else None
        except ValueError as e:
            raise HTTPException(422, "Last-Event-ID must be a number.") from e
        q = s.events.subscribe(after)

        async def stream():
            idle = 0.0
            try:
                yield ": connected\n\n"
                while not await request.is_disconnected():
                    try:
                        e = q.get_nowait()
                    except queue.Empty:
                        await asyncio.sleep(0.05)
                        idle += 0.05
                        if idle >= 15:
                            idle = 0
                            yield ": ping\n\n"
                        continue
                    if e is None:
                        return
                    idle = 0
                    yield f"id: {e['id']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n"
            finally:
                s.events.unsubscribe(q)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"cache-control": "no-store"})

    return app
