"""Wires the parts of the backend together."""

from __future__ import annotations

import logging
from datetime import datetime, tzinfo
from logging.handlers import RotatingFileHandler
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.agents.providers import Provider, load_provider
from backend.audit import AuditLog
from backend.config import DEFAULT_SETTINGS, Config
from backend.database.db import Database, now
from backend.execution.events import EventBus
from backend.memory.index import DocumentIndex
from backend.policies.engine import PolicyEngine
from backend.secrets_store import RedactingFilter, SecretStore


class Services:
    def __init__(self, config: Config):
        self.config = config
        self._log_to_file()
        self.db = Database(config.db_path)
        self.secrets = SecretStore(config.data_dir, config.use_keyring)
        self.audit = AuditLog(self.db, self.secrets.audit_key(), config.data_dir / "audit.anchor")
        self.events = EventBus()
        self.policy = PolicyEngine(self.db, config)
        self.index = DocumentIndex(self.db)
        self.allow_private_hosts = False  # only tests against a local web server turn this on
        self.provider_override: Provider | None = None
        if not self.db.one("SELECT 1 FROM profiles"):
            self.db.execute("INSERT INTO profiles(id,created_at) VALUES('local',?)", (now(),))

        from backend.execution.engine import Engine
        from backend.execution.scheduler import Scheduler
        from backend.execution.workflows import Workflows

        self.workflows = Workflows(self)
        self.engine = Engine(self)
        self.scheduler = Scheduler(self)

    def _log_to_file(self) -> None:
        handler = RotatingFileHandler(self.config.logs_dir / "backend.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        handler.addFilter(RedactingFilter())
        root = logging.getLogger("backend")
        for old in root.handlers[:]:
            root.removeHandler(old)
            old.close()
        root.addHandler(handler)
        root.setLevel(logging.INFO)

    def setting(self, key: str):
        return self.db.get_setting(key, DEFAULT_SETTINGS[key])

    def provider(self) -> Provider | None:
        return self.provider_override or load_provider(self.db, self.secrets)

    def timezone(self) -> tzinfo:
        if name := self.setting("timezone"):
            try:
                return ZoneInfo(name)
            except (ZoneInfoNotFoundError, ValueError):
                pass
        return datetime.now().astimezone().tzinfo  # type: ignore[return-value]

    def start(self) -> None:
        self.engine.recover()
        self.scheduler.start()

    def stop(self) -> None:
        self.scheduler.stop()
        self.engine.shutdown()
        self.events.close()
