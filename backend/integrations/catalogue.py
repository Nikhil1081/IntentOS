"""What IntentOS can connect to, with its real state on this computer."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.services import Services


def _browser() -> str | None:
    names = ("google-chrome", "chromium", "chrome", "msedge", "microsoft-edge")
    if sys.platform == "win32":
        for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
            if Path(p).exists():
                return Path(p).stem
    return next((n for n in names if shutil.which(n)), None)


def catalogue(s: Services) -> list[dict]:
    provider, browser = s.setting("provider"), _browser()

    def item(id_, name, kind, does, state, detail, link=None):
        return {"id": id_, "name": name, "kind": kind, "description": does, "state": state, "detail": detail, "settings": link}

    return [
        item("groq", "Groq", "AI", "Understands free-form requests, writes summaries and transcribes speech.",
             "connected" if provider == "groq" and s.secrets.get("groq_api_key") else "available",
             "Requests are sent to Groq. Documents only if you allow it.", "ai"),
        item("ollama", "Ollama", "AI", "Runs a language model and meaning-based search on this computer.",
             "connected" if provider == "ollama" else "available", "Needs the Ollama app and a downloaded model.", "ai"),
        item("browser", "Web pages", "Browser", "Reads approved sites in a separate browser without your sign-ins.",
             "connected" if browser else "unavailable", f"Uses {browser}." if browser else "Install Microsoft Edge or Google Chrome.", "permissions"),
        item("email", "Email drafts", "Email", "Creates drafts with attachments that open in your mail app.", "connected",
             "IntentOS never sends email.", None),
        item("calendar", "Local calendar", "Calendar", "Keeps events on this computer and exports them as an .ics file.", "connected",
             "Import the .ics file into Google Calendar or Outlook.", "schedules"),
        item("apps", "Applications and commands", "Desktop", "Opens approved programs and runs commands you have saved.", "connected",
             f"{len(s.db.all('SELECT id FROM applications'))} applications, {len(s.db.all('SELECT id FROM dev_commands'))} commands.", "permissions"),
        item("google", "Google Calendar and Gmail", "Email", "Two-way sync with a Google account.", "not_built",
             "Needs a registered Google OAuth app, which this version does not include.", None),
        item("microsoft", "Outlook and Microsoft 365", "Email", "Two-way sync with a Microsoft account.", "not_built",
             "Needs a registered Microsoft Entra app, which this version does not include.", None),
    ]
