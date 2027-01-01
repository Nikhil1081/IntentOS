"""Tamper-evident audit log: every record is HMAC-signed over the previous record's signature.

An anchor file holds the latest sequence number and signature, so cutting records off the end is
detected too. Someone who controls the user's OS account and credential store can still forge the
chain; docs/SECURITY.md says so.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

from backend.database.db import Database, dumps, now
from backend.secrets_store import redact

GENESIS = "0" * 64


class AuditLog:
    def __init__(self, db: Database, key: bytes, anchor: Path):
        self.db, self._key, self._anchor = db, key, anchor

    def _sign(self, *parts: str) -> str:
        return hmac.new(self._key, "\x1f".join(parts).encode(), hashlib.sha256).hexdigest()

    def record(self, actor: str, action: str, resource: str = "", result: str = "ok", **details: Any) -> None:
        resource, body = redact(resource), redact(dumps(details))
        with self.db.tx() as c:
            last = c.execute("SELECT seq, hash FROM audit_logs ORDER BY seq DESC LIMIT 1").fetchone()
            seq, prev = (last["seq"] + 1, last["hash"]) if last else (1, GENESIS)
            ts = now()
            digest = self._sign(str(seq), ts, actor, action, resource, result, body, prev)
            c.execute(
                "INSERT INTO audit_logs VALUES (?,?,?,?,?,?,?,?,?)",
                (seq, ts, actor, action, resource, result, body, prev, digest),
            )
            # Written inside the write lock, so anchors stay in order. If the commit then fails the
            # anchor is one ahead, which verify() reports rather than hides.
            tmp = self._anchor.with_suffix(".tmp")
            tmp.write_text(json.dumps({"seq": seq, "sig": self._sign("anchor", str(seq), digest)}))
            tmp.replace(self._anchor)

    def verify(self) -> dict:
        prev, count = GENESIS, 0
        for r in self.db.execute("SELECT * FROM audit_logs ORDER BY seq"):
            count += 1
            expected = self._sign(
                str(r["seq"]), r["timestamp"], r["actor"], r["action"], r["resource"], r["result"], r["details"], prev
            )
            if r["seq"] != count or r["prev_hash"] != prev or not hmac.compare_digest(expected, r["hash"]):
                return {"valid": False, "records": count, "broken_at": r["seq"], "reason": "record altered or missing"}
            prev = r["hash"]
        if count or self._anchor.exists():
            try:
                anchor = json.loads(self._anchor.read_text())
            except (OSError, ValueError):
                return {"valid": False, "records": count, "broken_at": count, "reason": "anchor missing"}
            if anchor.get("seq") != count or anchor.get("sig") != self._sign("anchor", str(count), prev):
                return {"valid": False, "records": count, "broken_at": count, "reason": "records removed from the end"}
        return {"valid": True, "records": count, "broken_at": None, "reason": None}
