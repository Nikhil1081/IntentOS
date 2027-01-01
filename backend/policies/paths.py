"""Path rules. Pure functions, no LLM, applied to fully resolved paths."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

WINDOWS = sys.platform == "win32"

_RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.I)
_SENSITIVE_DIRS = {
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".password-store", "gcloud", "keychains",
    "credentials", "protect", "vault",
}
_SENSITIVE_FILES = re.compile(
    r"^(\.env(\..+)?|id_(rsa|dsa|ecdsa|ed25519).*|.*\.(pem|ppk|pfx|p12|kdbx|keystore|jks)|\.netrc|_netrc|\.npmrc|"
    r"\.pypirc|\.git-credentials|ntuser\.dat.*|login data|cookies|key[34]\.db|logins\.json)$",
    re.I,
)


class PathRejected(ValueError):
    pass


def check_syntax(raw: str, windows: bool = WINDOWS) -> None:
    """Reject path spellings that can slip past prefix checks."""
    if not raw or not raw.strip():
        raise PathRejected("The path is empty.")
    if "\x00" in raw or any(ord(c) < 32 for c in raw):
        raise PathRejected("The path contains control characters.")
    if windows:
        if raw.startswith(("\\\\", "//")):
            raise PathRejected("Network and device paths are not supported.")
        rest = raw[2:] if re.match(r"^[A-Za-z]:", raw) else raw
        if ":" in rest:
            raise PathRejected("Alternate data streams are not supported.")
        for part in re.split(r"[\\/]", rest):
            if _RESERVED.match(part):
                raise PathRejected(f"'{part}' is a reserved device name.")
            if part not in (".", "..") and part != part.rstrip(". "):
                raise PathRejected("Path parts cannot end in a dot or a space.")


def canonical(path: str | Path) -> Path:
    """Resolve symlinks, '..', 8.3 names and case where the OS supports it."""
    return Path(os.path.realpath(str(path)))


def is_within(path: Path, root: Path) -> bool:
    p, r = os.path.normcase(str(path)), os.path.normcase(str(root))
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def sensitive_reason(path: Path) -> str | None:
    for part in path.parts[:-1] + (path.name,):
        if part.lower() in _SENSITIVE_DIRS:
            return f"'{part}' holds credentials"
    if _SENSITIVE_FILES.match(path.name):
        return f"'{path.name}' looks like a credentials file"
    return None


def system_roots() -> list[Path]:
    if WINDOWS:
        env = os.environ
        names = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "APPDATA", "LOCALAPPDATA")
        return [canonical(env[n]) for n in names if env.get(n)]
    return [Path(p) for p in ("/etc", "/bin", "/sbin", "/usr", "/boot", "/dev", "/proc", "/sys", "/System", "/Library")]


def grant_problem(path: Path, home: Path) -> str | None:
    """Why a folder is too broad or too dangerous to be granted at all."""
    if path.parent == path:
        return "A whole drive is too broad. Choose a specific folder."
    if is_within(canonical(home), path):
        return "Your whole home folder is too broad. Choose a folder inside it."
    for root in system_roots():
        if is_within(path, root) or is_within(root, path):
            return f"{root} is a system location."
    if reason := sensitive_reason(path):
        return f"This folder cannot be granted: {reason}."
    return None
