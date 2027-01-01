"""Runs scheduled workflows and reminders while IntentOS is open."""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter

from backend.database.db import iso, now, parse_iso

if TYPE_CHECKING:
    from backend.services import Services

log = logging.getLogger(__name__)
GRACE = timedelta(hours=1)


def next_run(schedule: str, timezone: str, after: datetime | None = None) -> datetime:
    if len(schedule.split()) != 5 or not croniter.is_valid(schedule):
        raise ValueError(f"'{schedule}' is not a valid schedule.")
    try:
        tz = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ValueError(f"'{timezone}' is not a known time zone.") from e
    return croniter(schedule, (after or datetime.now(UTC)).astimezone(tz)).get_next(datetime).astimezone(UTC)


class Scheduler:
    def __init__(self, services: Services, interval: float = 5):
        self.s, self.db, self.interval = services, services.db, interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def add(self, workflow_id: str, schedule: str, timezone: str, unattended: bool) -> dict:
        w = self.db.one("SELECT name, graph_json FROM workflows WHERE id=?", (workflow_id,))
        if not w:
            raise KeyError(workflow_id)
        sid, due = uuid.uuid4().hex[:12], iso(next_run(schedule, timezone))
        self.db.execute("INSERT INTO schedules(id,workflow_id,schedule,timezone,approved_hash,next_run_at,created_at) VALUES(?,?,?,?,?,?,?)",
                        (sid, workflow_id, schedule, timezone, self.s.workflows.hash(w["graph_json"]) if unattended else None, due, now()))
        self.s.audit.record("user", "schedule.created", w["name"], "ok", schedule=schedule, timezone=timezone, unattended=unattended)
        return self.get(sid)

    def get(self, sid: str) -> dict:
        r = next((x for x in self.list() if x["id"] == sid), None)
        if not r:
            raise KeyError(sid)
        return r

    def list(self) -> list[dict]:
        rows = self.db.all("SELECT s.*, w.name workflow_name, w.graph_json FROM schedules s JOIN workflows w ON w.id=s.workflow_id ORDER BY s.next_run_at")
        for r in rows:
            current = self.s.workflows.hash(r.pop("graph_json"))
            approved = r.pop("approved_hash")
            r["unattended"] = approved == current
            r["needs_reapproval"] = approved is not None and approved != current
            r["enabled"] = bool(r["enabled"])
        return rows

    def update(self, sid: str, enabled: bool | None = None, unattended: bool | None = None) -> dict:
        r = self.get(sid)
        if enabled is not None:
            self.db.execute("UPDATE schedules SET enabled=?, next_run_at=? WHERE id=?", (int(enabled), iso(next_run(r["schedule"], r["timezone"])), sid))
        if unattended is not None:
            w = self.db.one("SELECT graph_json FROM workflows WHERE id=?", (r["workflow_id"],))
            assert w
            self.db.execute("UPDATE schedules SET approved_hash=? WHERE id=?", (self.s.workflows.hash(w["graph_json"]) if unattended else None, sid))
        self.s.audit.record("user", "schedule.updated", r["workflow_name"], "ok", enabled=enabled, unattended=unattended)
        return self.get(sid)

    def delete(self, sid: str) -> None:
        r = self.get(sid)
        self.db.execute("DELETE FROM schedules WHERE id=?", (sid,))
        self.s.audit.record("user", "schedule.deleted", r["workflow_name"])

    def tick(self, at: datetime | None = None) -> None:
        t = at or datetime.now(UTC)
        for r in self.db.all("SELECT * FROM reminders WHERE status='scheduled' AND due_at<=?", (iso(t),)):
            self.db.execute("UPDATE reminders SET status='fired' WHERE id=?", (r["id"],))
            self.s.events.publish("reminder.due", id=r["id"], text=r["text"], due_at=r["due_at"])
        if self.s.setting("halted"):
            return
        for r in self.list():
            if not r["enabled"] or r["next_run_at"] > iso(t):
                continue
            late = t - parse_iso(r["next_run_at"])
            # Advance first: a crash between here and the run skips one run instead of repeating it.
            self.db.execute("UPDATE schedules SET next_run_at=?, last_run_at=?, last_result=? WHERE id=?",
                            (iso(next_run(r["schedule"], r["timezone"], t)), iso(t), "missed" if late > GRACE else "started", r["id"]))
            if late > GRACE:
                self.s.audit.record("scheduler", "schedule.missed", r["workflow_name"], "skipped", due=r["next_run_at"])
                continue
            try:
                self.s.workflows.run(r["workflow_id"], trigger="schedule", preapproved=r["unattended"])
            except Exception as e:
                log.exception("schedule %s failed to start", r["id"])
                self.db.execute("UPDATE schedules SET last_result=? WHERE id=?", (f"could not start: {e}"[:300], r["id"]))

    def start(self) -> None:
        def loop() -> None:
            while not self._stop.wait(self.interval):
                try:
                    self.tick()
                    self.db.execute("DELETE FROM memory_entries WHERE expires_at IS NOT NULL AND expires_at<?", (now(),))
                except Exception:
                    log.exception("scheduler tick failed")

        self._thread = threading.Thread(target=loop, daemon=True, name="scheduler")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(3)
