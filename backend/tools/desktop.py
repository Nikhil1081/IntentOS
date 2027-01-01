"""Applications, predefined commands, clipboard and notes."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from pydantic import Field

from backend.database.db import now
from backend.policies.engine import Requirement
from backend.secrets_store import redact
from backend.tools.base import (
    Cancelled,
    Change,
    Model,
    Preview,
    Tool,
    ToolContext,
    ToolError,
    Verification,
    unique,
)

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def clean_env() -> dict[str, str]:
    """Child processes do not inherit API keys or the backend token."""
    hidden = re.compile(r"^INTENTOS_|_API_KEY$|_TOKEN$|_SECRET$|^AUDIT_KEY$", re.I)
    return {k: v for k, v in os.environ.items() if not hidden.search(k)}


# applications -----------------------------------------------------------------
class OpenAppIn(Model):
    app_id: str = Field(description="Id of an application on the approved list.")


class OpenAppOut(Model):
    app_id: str
    name: str
    pid: int | None
    running: bool


def _app(app_id: str, ctx: ToolContext) -> dict:
    row = ctx.db.one("SELECT * FROM applications WHERE id=?", (app_id,))
    if not row:
        raise ToolError(f"'{app_id}' is not on the approved applications list. Add it in Permissions.")
    return row


def open_app(a: OpenAppIn, ctx: ToolContext) -> OpenAppOut:
    row = _app(a.app_id, ctx)
    path, args = row["path"], json.loads(row["args"])
    if not Path(path).exists():
        raise ToolError(f"{row['name']} is no longer at {path}.")
    if sys.platform == "win32" and path.lower().endswith(".lnk"):
        os.startfile(path)  # type: ignore[attr-defined]
        return OpenAppOut(app_id=a.app_id, name=row["name"], pid=None, running=True)
    argv = ["open", "-a", path, "--args", *args] if sys.platform == "darwin" and path.endswith(".app") else [path, *args]
    kwargs = {"creationflags": 0x00000008 | 0x00000200} if sys.platform == "win32" else {"start_new_session": True}
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=clean_env(), cwd=str(ctx.config.home), **kwargs)
    time.sleep(0.6)
    code = proc.poll()
    threading.Thread(target=proc.wait, daemon=True).start()
    if code not in (None, 0):
        raise ToolError(f"{row['name']} closed immediately with exit code {code}.")
    # Many launchers hand over to an existing window and exit with 0.
    return OpenAppOut(app_id=a.app_id, name=row["name"], pid=proc.pid, running=code is None)


# predefined commands ------------------------------------------------------------
class RunCommandIn(Model):
    command_id: str = Field(description="Id of a predefined command. Arguments cannot be changed.")


class RunCommandOut(Model):
    command_id: str
    exit_code: int
    output: str
    seconds: float


def _command(command_id: str, ctx: ToolContext) -> dict:
    row = ctx.db.one("SELECT * FROM dev_commands WHERE id=?", (command_id,))
    if not row:
        raise ToolError(f"'{command_id}' is not a predefined command. Add it in Permissions.")
    return row


def kill_tree(proc: subprocess.Popen) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, creationflags=NO_WINDOW)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def run_command(a: RunCommandIn, ctx: ToolContext) -> RunCommandOut:
    row = _command(a.command_id, ctx)
    if not Path(row["cwd"]).is_dir():
        raise ToolError(f"The command's folder {row['cwd']} no longer exists.")
    kwargs = {"creationflags": NO_WINDOW | 0x00000200} if sys.platform == "win32" else {"start_new_session": True}
    start, tail = time.monotonic(), []
    try:
        proc = subprocess.Popen(json.loads(row["argv"]), cwd=row["cwd"], env=clean_env(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, shell=False, **kwargs)
    except OSError as e:
        raise ToolError(f"The command could not start: {e.strerror or e}.") from e

    def pump() -> None:
        assert proc.stdout
        for raw in proc.stdout:
            line = redact(raw.decode("utf-8", "replace"))
            tail.append(line)
            del tail[:-400]
            ctx.emit("step.output", text=line)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    try:
        while proc.poll() is None:
            ctx.check()
            if time.monotonic() - start > row["timeout"]:
                raise ToolError(f"The command was stopped after {row['timeout']} seconds.")
            time.sleep(0.05)
    except (Cancelled, ToolError):
        kill_tree(proc)
        proc.wait(5)
        raise
    reader.join(2)
    out = RunCommandOut(command_id=a.command_id, exit_code=proc.returncode, output="".join(tail)[-20_000:],
                        seconds=round(time.monotonic() - start, 2))
    if proc.returncode:
        raise ToolError(f"{row['name']} finished with exit code {proc.returncode}.\n{out.output[-1500:]}")
    return out


def command_preview(a: RunCommandIn, ctx: ToolContext) -> Preview:
    row = _command(a.command_id, ctx)
    line = " ".join(json.loads(row["argv"]))
    return Preview(summary=f"Run {row['name']}", changes=[Change(op="run", source=line, target=row["cwd"])])


# clipboard ----------------------------------------------------------------------
class Empty(Model):
    pass


class ClipboardOut(Model):
    text: str
    characters: int


class ClipboardIn(Model):
    text: str = Field(max_length=100_000)


def _clip():
    import pyperclip

    return pyperclip


def read_clipboard(a: Empty, ctx: ToolContext) -> ClipboardOut:
    try:
        text = _clip().paste()
    except Exception as e:
        raise ToolError("The clipboard is not available on this system.") from e
    return ClipboardOut(text=text[:100_000], characters=len(text))


def write_clipboard(a: ClipboardIn, ctx: ToolContext) -> ClipboardOut:
    try:
        _clip().copy(a.text)
    except Exception as e:
        raise ToolError("The clipboard is not available on this system.") from e
    return ClipboardOut(text=a.text[:200], characters=len(a.text))


# notes ------------------------------------------------------------------------------
class NoteIn(Model):
    title: str = Field(min_length=1, max_length=120)
    content: str = ""


class NoteOut(Model):
    path: str
    title: str


def slug(text: str, fallback: str = "note") -> str:
    return re.sub(r"[^\w\- ]+", "", text).strip()[:80].strip() or fallback


def create_note(a: NoteIn, ctx: ToolContext) -> NoteOut:
    # A repeat after an interruption finds the note it already wrote.
    path = ctx.config.notes_dir / f"{slug(a.title)}.md"
    body = f"# {a.title}\n\n{a.content}\n"
    if path.exists() and path.read_text("utf-8") == body:
        return NoteOut(path=str(path), title=a.title)
    path = unique(path)
    with open(path, "x", encoding="utf-8", newline="\n") as f:
        f.write(body)
    return NoteOut(path=str(path), title=a.title)


class NotesOut(Model):
    notes: list[dict]


def list_notes(a: Empty, ctx: ToolContext) -> NotesOut:
    files = sorted(ctx.config.notes_dir.glob("*.md"), key=lambda p: -p.stat().st_mtime)
    return NotesOut(notes=[{"name": p.stem, "path": str(p), "preview": p.read_text("utf-8")[:300],
                            "modified": datetime.fromtimestamp(p.stat().st_mtime, UTC).astimezone().isoformat()} for p in files[:200]])


# reminders and calendar ---------------------------------------------------------------
class ReminderIn(Model):
    text: str = Field(min_length=1, max_length=300)
    due_at: datetime = Field(description="ISO 8601 date and time with UTC offset.")


class RecordOut(Model):
    id: str
    title: str
    at: str


def _future(dt: datetime, ctx: ToolContext) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=ctx.services.timezone())


def create_reminder(a: ReminderIn, ctx: ToolContext) -> RecordOut:
    from backend.database.db import iso

    due = _future(a.due_at, ctx)
    if due < datetime.now(due.tzinfo):
        raise ToolError("That time has already passed.")
    rid = f"{ctx.task_id}.{ctx.step_key}"  # stable, so a retry cannot create a second reminder
    ctx.db.execute("INSERT OR REPLACE INTO reminders(id,text,due_at,created_at) VALUES(?,?,?,?)", (rid, a.text, iso(due), now()))
    return RecordOut(id=rid, title=a.text, at=due.isoformat())


class EventIn(Model):
    title: str = Field(min_length=1, max_length=200)
    starts_at: datetime
    duration_minutes: int = Field(60, ge=5, le=60 * 24 * 14)
    location: str = ""
    notes: str = ""


def add_event(a: EventIn, ctx: ToolContext) -> RecordOut:
    from datetime import timedelta

    from backend.database.db import iso

    start, eid = _future(a.starts_at, ctx), f"{ctx.task_id}.{ctx.step_key}"
    ctx.db.execute("INSERT OR REPLACE INTO calendar_events(id,title,starts_at,ends_at,location,notes) VALUES(?,?,?,?,?,?)",
                   (eid, a.title, iso(start), iso(start + timedelta(minutes=a.duration_minutes)), a.location, a.notes))
    return RecordOut(id=eid, title=a.title, at=start.isoformat())


class EventsIn(Model):
    days: int = Field(7, ge=1, le=366)


class EventsOut(Model):
    events: list[dict]


def list_events(a: EventsIn, ctx: ToolContext) -> EventsOut:
    from datetime import UTC, timedelta

    from backend.database.db import iso

    t = datetime.now(UTC)
    return EventsOut(events=ctx.db.all("SELECT * FROM calendar_events WHERE ends_at>=? AND starts_at<? ORDER BY starts_at",
                                       (iso(t), iso(t + timedelta(days=a.days)))))


def _when(dt: datetime, ctx: ToolContext) -> str:
    return _future(dt, ctx).astimezone(ctx.services.timezone()).strftime("%a %d %b %Y, %H:%M")


TOOLS = [
    Tool("apps.open", "Open an application", "Open an application from the approved list.", OpenAppIn, OpenAppOut, "execute", open_app,
         lambda a, o, c: Verification.of(("The application started", o.running or o.pid is not None,
                                          "" if o.running else "handed over to a running instance")),
         lambda a, c: [Requirement("application", a.app_id, "open")],
         lambda a, c: Preview(summary=f"Open {_app(a.app_id, c)['name']}",
                              changes=[Change(op="open", target=_app(a.app_id, c)["path"])]), timeout=20, idempotent=False),
    Tool("dev.run_command", "Run a saved command", "Run a predefined development command. Its arguments are fixed.", RunCommandIn,
         RunCommandOut, "execute", run_command, lambda a, o, c: Verification.of(("The command reported success", o.exit_code == 0)),
         lambda a, c: [Requirement("command", a.command_id, "run")], command_preview, timeout=3600, idempotent=False, untrusted_output=True),
    Tool("clipboard.read", "Read the clipboard", "Read the text on the clipboard.", Empty, ClipboardOut, "read", read_clipboard,
         lambda a, o, c: Verification.of(("The clipboard was read", True)),
         lambda a, c: [Requirement("clipboard", "text", "read")], confirm="The clipboard can hold passwords or private text.",
         timeout=10, untrusted_output=True),
    Tool("clipboard.write", "Copy to the clipboard", "Replace the clipboard text.", ClipboardIn, ClipboardOut, "write", write_clipboard,
         lambda a, o, c: Verification.of(("The clipboard holds the text",
                                          _clip().paste().replace("\r\n", "\n") == a.text.replace("\r\n", "\n"))),
         lambda a, c: [Requirement("clipboard", "text", "write")], timeout=10, untrusted_ok=frozenset({"text"})),
    Tool("notes.create", "Create a note", "Save a local Markdown note.", NoteIn, NoteOut, "write", create_note,
         lambda a, o, c: Verification.of(("The note is saved", Path(o.path).is_file()),
                                         ("Its content matches", a.content in Path(o.path).read_text("utf-8"))),
         preview=lambda a, c: Preview(summary=f"Save the note “{a.title}”", changes=[Change(op="create", target=f"Notes/{slug(a.title)}.md")]),
         untrusted_ok=frozenset({"content"})),
    Tool("notes.list", "List notes", "List saved notes, newest first.", Empty, NotesOut, "read", list_notes,
         lambda a, o, c: Verification.of(("Notes were listed", True))),
    Tool("reminders.create", "Set a reminder", "Show a notification at a set time while IntentOS is running.", ReminderIn, RecordOut, "write",
         create_reminder, lambda a, o, c: Verification.of(("The reminder is stored", bool(c.db.one("SELECT 1 FROM reminders WHERE id=?", (o.id,))))),
         preview=lambda a, c: Preview(summary=f"Remind you: {a.text}", changes=[Change(op="schedule", detail=_when(a.due_at, c))])),
    Tool("calendar.add_event", "Add a calendar event", "Add an event to the local IntentOS calendar.", EventIn, RecordOut, "write", add_event,
         lambda a, o, c: Verification.of(("The event is stored", bool(c.db.one("SELECT 1 FROM calendar_events WHERE id=?", (o.id,))))),
         preview=lambda a, c: Preview(summary=f"Add “{a.title}” to the calendar", changes=[Change(op="schedule", detail=_when(a.starts_at, c))]),
         untrusted_ok=frozenset({"notes"})),
    Tool("calendar.list_events", "List calendar events", "List upcoming events from the local calendar.", EventsIn, EventsOut, "read", list_events,
         lambda a, o, c: Verification.of(("Events were listed", True))),
]
