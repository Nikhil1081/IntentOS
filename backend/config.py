"""Paths and defaults. Everything user-specific lives under one data directory."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path


def default_data_dir() -> Path:
    if override := os.environ.get("INTENTOS_DATA_DIR"):
        return Path(override)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "IntentOS"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "IntentOS"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "IntentOS"


DEFAULT_SETTINGS: dict = {
    "read_only": False,
    "halted": False,
    "onboarded": False,
    "auto_run_read_only_plans": True,
    "provider": "none",  # none | groq | ollama | custom
    "groq_model": "openai/gpt-oss-120b",
    "groq_base_url": "https://api.groq.com/openai/v1",
    "whisper_model": "whisper-large-v3-turbo",
    "ollama_model": "llama3.2",
    "ollama_base_url": "http://127.0.0.1:11434/v1",
    "ollama_embed_model": "nomic-embed-text",
    "custom_model": "",
    "custom_base_url": "",
    "embedder": "local",  # local | ollama
    "send_documents_to_cloud": False,
    "timezone": "",
}


@dataclass
class Config:
    data_dir: Path = field(default_factory=default_data_dir)
    home: Path = field(default_factory=Path.home)
    use_keyring: bool = True

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.home = Path(self.home)
        for p in (self.data_dir, self.notes_dir, self.drafts_dir, self.trash_dir, self.logs_dir):
            p.mkdir(parents=True, exist_ok=True)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "intentos.db"

    @property
    def notes_dir(self) -> Path:
        return self.data_dir / "notes"

    @property
    def drafts_dir(self) -> Path:
        return self.data_dir / "drafts"

    @property
    def trash_dir(self) -> Path:
        return self.data_dir / "recovery"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def known_folders(self) -> dict[str, Path]:
        names = ("Downloads", "Documents", "Desktop", "Pictures", "Music", "Videos")
        found = {n.lower(): self.home / n for n in names}
        # OneDrive commonly redirects Desktop and Documents on Windows.
        for n in ("Documents", "Desktop", "Pictures"):
            redirected = self.home / "OneDrive" / n
            if not found[n.lower()].exists() and redirected.exists():
                found[n.lower()] = redirected
        return found
