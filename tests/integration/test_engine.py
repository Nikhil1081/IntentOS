"""The execution lifecycle: approval, cancellation, recovery, undo and restart."""

import json
import sys
import threading
import time

import pytest

from backend.database.db import now
from backend.execution.engine import Conflict
from backend.execution.plan import Plan, Step
from backend.tools.registry import REGISTRY
from tests.conftest import approve, ask, settle, write


def names(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_organize_previews_then_moves_then_undoes(granted, home):
    d = home / "Downloads"
    for n in ("a.pdf", "b.JPG", "c.xyz", "half.crdownload"):
        write(d / n, n)
    write(d / "Documents" / "a.pdf", "already here")
    t = ask(granted, "Organize my Downloads folder by file type", yes=False)
    assert t["status"] == "AWAITING_APPROVAL" and names(d) == ["Documents/a.pdf", "a.pdf", "b.JPG", "c.xyz", "half.crdownload"]
    assert len(t["steps"][0]["preview"]["changes"]) == 3
    t = approve(granted, t)
    assert t["status"] == "COMPLETED", t["error"]
    assert names(d) == ["Documents/a (1).pdf", "Documents/a.pdf", "Images/b.JPG", "Other/c.xyz", "half.crdownload"]
    assert (d / "Documents/a.pdf").read_text() == "already here"
    assert granted.engine.undo(t["id"]) == {"restored": 5, "problems": []}
    assert names(d) == ["Documents/a.pdf", "a.pdf", "b.JPG", "c.xyz", "half.crdownload"] and not (d / "Images").exists()


def test_only_previewed_files_are_touched(granted, home):
    write(home / "Downloads/a.pdf")
    t = ask(granted, "organize Downloads", yes=False)
    write(home / "Downloads/later.pdf")
    assert approve(granted, t)["status"] == "COMPLETED"
    assert names(home / "Downloads") == ["Documents/a.pdf", "later.pdf"]


def test_stale_approval_is_refused(granted, home):
    write(home / "Downloads/a.pdf")
    t = ask(granted, "organize Downloads", yes=False)
    write(home / "Downloads/b.pdf")
    fresh = granted.engine.refresh(t["id"])
    with pytest.raises(Conflict, match="plan changed"):
        granted.engine.approve(t["id"], t["approval"]["hash"])
    assert fresh["approval"]["hash"] != t["approval"]["hash"]


def test_destructive_step_needs_its_own_confirmation(granted, home):
    f = write(home / "Downloads/junk.tmp", "keep me safe")
    t = ask(granted, "Delete all .tmp files in Downloads", yes=False)
    assert t["approval"]["confirm"] == ["s2"]
    with pytest.raises(Conflict, match="Confirm"):
        granted.engine.approve(t["id"], t["approval"]["hash"])
    assert f.exists()
    t = approve(granted, t)
    assert t["status"] == "COMPLETED" and not f.exists()
    granted.engine.undo(t["id"])
    assert f.read_text() == "keep me safe"


def test_read_only_plan_runs_without_asking(granted, home):
    write(home / "Documents/final year project.pdf")
    t = ask(granted, "Find all PDFs named final in Documents", yes=False)
    assert t["status"] == "COMPLETED" and t["steps"][0]["output"]["count"] == 1
    assert granted.db.one("SELECT decision FROM approvals WHERE task_id=?", (t["id"],))["decision"] == "auto"


def test_cancel_stops_part_way_and_can_be_undone_or_retried(granted, home, monkeypatch):
    d = home / "Downloads"
    for i in range(40):
        write(d / f"f{i:02}.pdf", str(i))
    from backend.tools import base

    real, started = base._move, threading.Event()

    def slow(src, dst):
        time.sleep(0.03)
        real(src, dst)
        started.set()

    monkeypatch.setattr(base, "_move", slow)
    t = ask(granted, "organize Downloads", yes=False)
    granted.engine.approve(t["id"], t["approval"]["hash"])
    started.wait(5)
    t = granted.engine.cancel(t["id"])
    moved = len(list((d / "Documents").iterdir()))
    assert t["status"] == "CANCELLED" and 0 < moved < 40
    monkeypatch.setattr(base, "_move", real)
    granted.engine.retry(t["id"])
    t = settle(granted, t["id"])
    assert t["status"] == "COMPLETED", t["error"]
    assert len(list((d / "Documents").iterdir())) == 40
    assert granted.engine.undo(t["id"])["problems"] == []
    assert len([p for p in d.iterdir() if p.is_file()]) == 40


def test_interrupted_move_resumes_after_restart(make, home):
    s = make()
    s.policy.grant("folder", str(home / "Downloads"), "write")
    d = home / "Downloads"
    for n in "abcd":
        write(d / f"{n}.pdf", n)
    t = ask(s, "organize Downloads", yes=False)
    # Simulate a crash: one file fully moved, one moved but not yet recorded as done, task left EXECUTING.
    (d / "Documents").mkdir()
    for name, status in (("a", "done"), ("b", "pending")):
        src, dst = d / f"{name}.pdf", d / "Documents" / f"{name}.pdf"
        src.rename(dst)
        s.db.execute("INSERT INTO file_ops(task_id,step_id,op,src,dst,status,created_at) VALUES(?,?,?,?,?,?,?)",
                     (t["id"], "s1", "move", str(src), str(dst), status, now()))
    s.db.execute("UPDATE tasks SET status='EXECUTING', approved_hash='x' WHERE id=?", (t["id"],))
    s.db.execute("UPDATE task_steps SET status='RUNNING' WHERE task_id=?", (t["id"],))
    again = make(start=True)
    done = settle(again, t["id"])
    assert done["status"] == "COMPLETED", done["error"]
    assert names(d) == [f"Documents/{n}.pdf" for n in "abcd"]
    assert [r["action"] for r in again.db.all("SELECT action FROM audit_logs WHERE action='task.recovered'")]
    assert again.engine.undo(t["id"])["problems"] == [] and names(d) == [f"{n}.pdf" for n in "abcd"]


def test_unrepeatable_step_waits_for_the_user_after_restart(make, home):
    s = make()
    s.db.execute("INSERT INTO dev_commands VALUES('hello','Hello',?,?,60)", (json.dumps([sys.executable, "-c", "print(1)"]), str(home)))
    s.policy.grant("command", "hello", "run")
    t = ask(s, "run hello", yes=False)
    s.db.execute("UPDATE tasks SET status='EXECUTING', approved_hash='x' WHERE id=?", (t["id"],))
    s.db.execute("UPDATE task_steps SET status='RUNNING' WHERE task_id=?", (t["id"],))
    again = make(start=True)
    t = again.engine.task(t["id"])
    assert t["status"] == "PAUSED" and "may have happened" in t["error"]
    again.engine.resume(t["id"])
    assert settle(again, t["id"])["status"] == "COMPLETED"


def test_state_survives_restart(make, home):
    s = make()
    s.policy.grant("folder", str(home / "Downloads"), "write")
    write(home / "Downloads/a.pdf")
    t = ask(s, "organize Downloads", yes=False)
    again = make(start=True)
    assert again.engine.task(t["id"])["approval"] == t["approval"]
    again.engine.approve(t["id"], t["approval"]["hash"])
    assert settle(again, t["id"])["status"] == "COMPLETED"


def test_command_is_killed_with_its_children_on_cancel(granted, home):
    mark = home / "mark"
    child = f"import time; time.sleep(1.5); open({str(mark)!r},'w')"
    parent = f"import subprocess,sys; subprocess.run([sys.executable,'-c',{child!r}])"
    granted.db.execute("INSERT INTO dev_commands VALUES('slow','Slow',?,?,60)", (json.dumps([sys.executable, "-c", parent]), str(home)))
    granted.policy.grant("command", "slow", "run")
    t = ask(granted, "run slow", yes=False)
    granted.engine.approve(t["id"], t["approval"]["hash"], t["approval"]["confirm"])
    time.sleep(0.6)
    assert granted.engine.cancel(t["id"])["status"] == "CANCELLED"
    time.sleep(1.6)
    assert not mark.exists()


def test_emergency_stop_blocks_everything_until_resumed(granted, home):
    write(home / "Downloads/a.pdf")
    t = ask(granted, "organize Downloads", yes=False)
    granted.engine.emergency_stop()
    with pytest.raises(Conflict):
        granted.engine.submit("organize Downloads")
    t = approve(granted, t)
    assert t["status"] == "FAILED" and (home / "Downloads/a.pdf").exists()


def test_transient_failure_is_retried_and_permanent_is_not(granted, monkeypatch):
    from backend.tools.base import ToolError

    tool, calls = REGISTRY["notes.list"], []
    real = tool.run

    def flaky(a, c):
        calls.append(1)
        if len(calls) < 3:
            raise ToolError("busy", transient=True)
        return real(a, c)

    monkeypatch.setattr(tool, "run", flaky)
    assert ask(granted, "list my notes")["status"] == "COMPLETED" and len(calls) == 3
    calls.clear()
    monkeypatch.setattr(tool, "run", lambda a, c: calls.append(1) or (_ for _ in ()).throw(ToolError("no")))
    assert ask(granted, "list my notes")["status"] == "FAILED" and len(calls) == 1


def test_timeout_fails_the_step(granted, monkeypatch):
    tool = REGISTRY["notes.list"]
    monkeypatch.setattr(tool, "timeout", 0.2)
    monkeypatch.setattr(tool, "run", lambda a, c: [c.check() or time.sleep(0.02) for _ in range(500)])
    t = ask(granted, "list my notes")
    assert t["status"] == "FAILED" and "longer than" in t["error"]


def test_failed_verification_is_reported_as_failure(granted, monkeypatch):
    from backend.tools.desktop import NoteOut

    monkeypatch.setattr(REGISTRY["notes.create"], "run", lambda a, c: NoteOut(path="/nowhere/x.md", title="x"))
    t = ask(granted, "create a note saying hello")
    assert t["status"] == "FAILED" and "Check failed" in t["error"]


def test_late_preview_asks_again(granted, home):
    """A removal whose targets are unknown until run time must stop and show them first."""
    write(home / "Documents/topic one.txt", "alpha beta gamma delta " * 20)
    ask(granted, "index Documents")
    plan = Plan(goal="g", steps=[Step(id="s1", tool="documents.search", args={"query": "alpha beta"}),
                                 Step(id="s2", tool="files.trash", args={"paths": "{{s1.paths}}"})])
    t = settle(granted, granted.engine.submit("x", plan=plan))
    t = approve(granted, t)
    assert t["status"] == "AWAITING_APPROVAL" and t["approval"]["step"] == "s2"
    assert (home / "Documents/topic one.txt").exists() and len(t["steps"][1]["preview"]["changes"]) == 1
    assert approve(granted, t)["status"] == "COMPLETED"
