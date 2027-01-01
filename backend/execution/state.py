"""The task state machine. Every transition is checked and written in one transaction."""

from __future__ import annotations

from backend.database.db import Database, now

TRANSITIONS: dict[str, set[str]] = {
    "CREATED": {"PLANNING", "CANCELLED", "FAILED"},
    "PLANNING": {"AWAITING_APPROVAL", "FAILED", "CANCELLED"},
    "AWAITING_APPROVAL": {"EXECUTING", "CANCELLED", "FAILED", "PLANNING"},
    # Back to AWAITING_APPROVAL happens at manual approval nodes and late previews.
    "EXECUTING": {"VERIFYING", "AWAITING_APPROVAL", "PAUSED", "FAILED", "CANCELLED", "RECOVERED"},
    "VERIFYING": {"COMPLETED", "FAILED", "CANCELLED", "RECOVERED"},
    "PAUSED": {"EXECUTING", "CANCELLED"},
    "RECOVERED": {"EXECUTING", "PAUSED", "CANCELLED", "FAILED"},
    "FAILED": {"EXECUTING", "PLANNING"},
    "CANCELLED": {"EXECUTING", "PLANNING"},
    "COMPLETED": set(),
}
ACTIVE = ("CREATED", "PLANNING", "EXECUTING", "VERIFYING", "RECOVERED")
FINAL = ("COMPLETED", "FAILED", "CANCELLED")


class InvalidTransition(ValueError):
    pass


def transition(db: Database, task_id: str, to: str, **fields) -> str:
    """Move a task to a new state. Returns the previous state."""
    with db.tx() as c:
        row = c.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise KeyError(task_id)
        if to not in TRANSITIONS[row["status"]]:
            raise InvalidTransition(f"A task that is {row['status'].lower().replace('_', ' ')} cannot become {to.lower().replace('_', ' ')}.")
        values = {"status": to, "updated_at": now(), **fields}
        c.execute(f"UPDATE tasks SET {', '.join(f'{k}=?' for k in values)} WHERE id=?", (*values.values(), task_id))
        if to in FINAL or to in ("EXECUTING", "PAUSED", "AWAITING_APPROVAL"):
            c.execute("UPDATE workflow_runs SET status=?, finished_at=? WHERE task_id=?", (to, now() if to in FINAL else None, task_id))
        return row["status"]
