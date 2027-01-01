from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

from backend.config import Config
from backend.services import Services

ROOT = Path(__file__).parents[1]


def scratch_root() -> str | None:
    """Windows keeps temporary files in AppData, which IntentOS rightly refuses to touch. Use the repository instead."""
    if sys.platform != "win32":
        return None
    (ROOT / ".scratch").mkdir(exist_ok=True)
    return str(ROOT / ".scratch")


def pytest_configure(config):
    if (root := scratch_root()) and not config.option.basetemp:
        config.option.basetemp = str(Path(root) / "pytest")


@pytest.fixture
def home(tmp_path: Path) -> Path:
    h = Path(os.path.realpath(tmp_path)) / "home"  # Windows runners hand out 8.3 short paths
    for n in ("Downloads", "Documents", "Desktop"):
        (h / n).mkdir(parents=True)
    return h


@pytest.fixture
def make(home: Path, tmp_path: Path):
    """Build a backend on the same data directory as often as needed, like restarting the app."""
    made: list[Services] = []

    def build(start: bool = False) -> Services:
        s = Services(Config(data_dir=tmp_path / "data", home=home, use_keyring=False))
        s.db.set_setting("timezone", "Asia/Kolkata")
        made.append(s)
        if start:
            s.start()
        return s

    yield build
    for s in made:
        s.stop()
        s.db.close()


@pytest.fixture
def s(make) -> Services:
    return make()


@pytest.fixture
def granted(s: Services, home: Path) -> Services:
    for n in ("Downloads", "Documents"):
        s.policy.grant("folder", str(home / n), "delete")
    return s


def settle(s: Services, tid: str, *states: str, timeout: float = 20) -> dict:
    states = states or ("AWAITING_APPROVAL", "COMPLETED", "FAILED", "CANCELLED", "PAUSED")
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        t = s.engine.wait(tid, 1)
        if t["status"] in states and s.engine._controls[tid].finished.is_set():
            return t
        time.sleep(0.01)
    raise AssertionError(f"{tid} is still {t['status']}: {t['error']}")


def approve(s: Services, t: dict) -> dict:
    a = t["approval"]
    s.engine.approve(t["id"], a["hash"], a["confirm"])
    return settle(s, t["id"])


def ask(s: Services, prompt: str, attachments: list[str] | None = None, yes: bool = True) -> dict:
    """Submit a prompt and, like a user would, approve whatever is asked until it ends."""
    t = settle(s, s.engine.submit(prompt, attachments))
    for _ in range(10):
        if not yes or t["status"] != "AWAITING_APPROVAL" or t["approval"]["blocked"]:
            break
        t = approve(s, t)
    return t


def write(path: Path, text: str = "x", days_old: float = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if days_old:
        os.utime(path, (time.time() - days_old * 86400,) * 2)
    return path


def make_pdf(path: Path, *pages: str) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate

    path.parent.mkdir(parents=True, exist_ok=True)
    style, flow = getSampleStyleSheet()["BodyText"], []
    for p in pages:
        flow += [Paragraph(p, style), PageBreak()]
    SimpleDocTemplate(str(path), pagesize=A4).build(flow)
    return path
