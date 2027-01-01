from __future__ import annotations

from backend.tools import communication, control, desktop, documents, files
from backend.tools.base import Tool

REGISTRY: dict[str, Tool] = {
    t.name: t for m in (files, documents, desktop, communication, control) for t in m.TOOLS
}
