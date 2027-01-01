"""Deterministic permission decisions. No language model is consulted here."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit

from backend.database.db import Database, now
from backend.policies import paths

if TYPE_CHECKING:
    from backend.config import Config
    from backend.tools.base import Tool

Capability = Literal["read", "write", "delete", "open", "run", "navigate", "use"]
CAPABILITIES: dict[str, set[str]] = {
    "folder": {"read", "write", "delete"},
    "application": {"open"},
    "command": {"run"},
    "domain": {"navigate"},
    "clipboard": {"read", "write"},
}
# delete implies write implies read, for folders only
_IMPLIES = {"read": ("read", "write", "delete"), "write": ("write", "delete"), "delete": ("delete",)}


@dataclass(frozen=True)
class Requirement:
    resource_type: str
    resource: str
    capability: str


@dataclass
class Decision:
    effect: Literal["allow", "confirm", "deny"]
    reason: str
    missing: list[dict] = field(default_factory=list)

    def dict(self) -> dict:
        return asdict(self)


class PolicyError(PermissionError):
    def __init__(self, decision: Decision):
        super().__init__(decision.reason)
        self.decision = decision


def normalise_domain(value: str) -> str:
    host = urlsplit(value if "//" in value else f"https://{value}").hostname or ""
    return host.lower().rstrip(".").removeprefix("www.")


class PolicyEngine:
    def __init__(self, db: Database, config: Config):
        self.db, self.config = db, config
        # Session grants do not survive a restart.
        db.execute("DELETE FROM permissions WHERE scope='session'")

    # grants -------------------------------------------------------------
    def grants(self, resource_type: str | None = None) -> list[dict]:
        sql, params = "SELECT * FROM permissions", ()
        if resource_type:
            sql, params = sql + " WHERE resource_type=?", (resource_type,)
        return self.db.all(sql + " ORDER BY resource_type, resource, capability", params)

    def grant(self, resource_type: str, resource: str, capability: str, scope: str = "persistent") -> dict:
        if capability not in CAPABILITIES.get(resource_type, set()):
            raise ValueError(f"'{capability}' is not a valid capability for {resource_type}.")
        if resource_type == "folder":
            paths.check_syntax(resource)
            path = paths.canonical(Path(resource).expanduser())
            if not path.is_dir():
                raise ValueError(f"{resource} is not a folder on this computer.")
            if problem := paths.grant_problem(path, self.config.home):
                raise ValueError(problem)
            if paths.is_within(path, paths.canonical(self.config.data_dir)) or paths.is_within(
                paths.canonical(self.config.data_dir), path
            ):
                raise ValueError("IntentOS's own data folder cannot be granted.")
            resource = str(path)
        elif resource_type == "domain":
            resource = normalise_domain(resource)
            if "." not in resource:
                raise ValueError("Enter a domain such as example.com.")
        self.db.execute(
            "INSERT INTO permissions(resource_type,resource,capability,scope,granted_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(resource_type,resource,capability) DO UPDATE SET scope=excluded.scope, granted_at=excluded.granted_at",
            (resource_type, resource, capability, scope, now()),
        )
        row = self.db.one(
            "SELECT * FROM permissions WHERE resource_type=? AND resource=? AND capability=?",
            (resource_type, resource, capability),
        )
        assert row
        return row

    def revoke(self, permission_id: int) -> dict | None:
        row = self.db.one("SELECT * FROM permissions WHERE id=?", (permission_id,))
        if row:
            self.db.execute("DELETE FROM permissions WHERE id=?", (permission_id,))
        return row

    # checks -------------------------------------------------------------
    def check_path(self, raw: str | Path, capability: str) -> Decision:
        try:
            paths.check_syntax(str(raw))
        except paths.PathRejected as e:
            return Decision("deny", str(e))
        path = paths.canonical(raw)
        if paths.is_within(path, paths.canonical(self.config.data_dir)):
            return Decision("deny", "IntentOS's own data folder is off limits to tools.")
        if reason := paths.sensitive_reason(path):
            return Decision("deny", f"Blocked: {reason}.")
        accepted = _IMPLIES[capability]
        for g in self.grants("folder"):
            if g["capability"] in accepted and paths.is_within(path, Path(g["resource"])):
                return Decision("allow", f"{capability} access granted to {g['resource']}")
        folder = path if path.is_dir() else path.parent
        while not folder.exists() and folder.parent != folder:
            folder = folder.parent
        missing = []
        if not paths.grant_problem(folder, self.config.home):
            missing = [{"resource_type": "folder", "resource": str(folder), "capability": capability}]
        return Decision("deny", f"No {capability} access to {folder}.", missing)

    def allows_path(self, raw: str | Path, capability: str) -> bool:
        return self.check_path(raw, capability).effect == "allow"

    def check_requirement(self, req: Requirement) -> Decision:
        if req.resource_type == "folder":
            return self.check_path(req.resource, req.capability)
        resource = normalise_domain(req.resource) if req.resource_type == "domain" else req.resource
        for g in self.grants(req.resource_type):
            if g["capability"] != req.capability:
                continue
            if g["resource"] == resource:
                return Decision("allow", "granted")
            if req.resource_type == "domain" and resource.endswith("." + g["resource"]):
                return Decision("allow", "granted")
        return Decision(
            "deny",
            f"No permission to {req.capability} {req.resource_type} '{resource}'.",
            [{"resource_type": req.resource_type, "resource": resource, "capability": req.capability}],
        )

    def evaluate(self, tool: Tool, requirements: list[Requirement]) -> Decision:
        """Decide a step. Called when planning and again right before the step runs."""
        if self.db.get_setting("halted", False):
            return Decision("deny", "Emergency stop is active.")
        if tool.risk != "read" and self.db.get_setting("read_only", False):
            return Decision("deny", "Read-only mode is on.")
        reasons, missing = [], []
        for req in requirements:
            d = self.check_requirement(req)
            if d.effect == "deny":
                reasons.append(d.reason)
                missing += [m for m in d.missing if m not in missing]
        if reasons:
            # A denial without a grant that could fix it is final.
            return Decision("deny", " ".join(dict.fromkeys(reasons)), missing)
        if tool.confirm:
            return Decision("confirm", tool.confirm)
        return Decision("allow", "Within granted permissions.")

    @staticmethod
    def check_taint(tool: Tool, tainted_args: set[str]) -> Decision | None:
        """Text that came from a document or website may only fill a tool's content fields."""
        bad = sorted(tainted_args - tool.untrusted_ok)
        if bad:
            return Decision("deny", f"Text from a document or website cannot be used as {', '.join(bad)} of {tool.name}.")
        return None
