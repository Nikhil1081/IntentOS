"""API keys live in the OS credential store. They are never written to disk in plain text."""

from __future__ import annotations

import logging
import os
import re
import secrets
from pathlib import Path

SERVICE = "IntentOS"
SECRET_PATTERN = re.compile(
    r"(gsk_[A-Za-z0-9]{8,}|sk-[A-Za-z0-9_\-]{12,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|Bearer\s+[A-Za-z0-9._\-]{8,})"
)


def redact(text: str) -> str:
    return SECRET_PATTERN.sub("[redacted]", text)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = redact(record.getMessage()), ()
        if record.exc_info:
            formatted = logging.Formatter().formatException(record.exc_info)
            record.msg += "\n" + redact(formatted)
            record.exc_info = None
        return True


class SecretStore:
    def __init__(self, data_dir: Path, use_keyring: bool = True):
        self._data_dir = data_dir
        self._memory: dict[str, str] = {}
        self._keyring = self._load_keyring() if use_keyring else None

    @staticmethod
    def _load_keyring():
        try:
            import keyring
            from keyring.backends.fail import Keyring as Fail

            return None if isinstance(keyring.get_keyring(), Fail) else keyring
        except Exception:
            return None

    @property
    def backend(self) -> str:
        return type(self._keyring.get_keyring()).__module__ if self._keyring else "memory"

    @property
    def persistent(self) -> bool:
        return self._keyring is not None

    def get(self, name: str) -> str | None:
        if self._keyring:
            try:
                if value := self._keyring.get_password(SERVICE, name):
                    return value
            except Exception:
                logging.getLogger(__name__).warning("credential store read failed for %s", name)
        return self._memory.get(name) or os.environ.get(name.upper())

    def set(self, name: str, value: str) -> bool:
        """Returns True when the secret survives a restart."""
        if self._keyring:
            try:
                self._keyring.set_password(SERVICE, name, value)
                return True
            except Exception:
                logging.getLogger(__name__).warning("credential store write failed for %s", name)
        self._memory[name] = value
        return False

    def delete(self, name: str) -> None:
        self._memory.pop(name, None)
        if self._keyring:
            try:
                self._keyring.delete_password(SERVICE, name)
            except Exception:
                pass

    def audit_key(self) -> bytes:
        """Signing key for the audit chain. Falls back to an owner-only file without a credential store."""
        if self._keyring and (value := self.get("audit_key")):
            return bytes.fromhex(value)
        file = self._data_dir / "audit.key"
        if file.exists():
            return bytes.fromhex(file.read_text())
        key = secrets.token_bytes(32)
        if not self.set("audit_key", key.hex()):
            fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(key.hex())
        return key
