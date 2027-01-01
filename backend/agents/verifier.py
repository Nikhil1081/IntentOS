"""Verification Agent: independent checks of what actually happened, never the tool's own word."""

from __future__ import annotations

from typing import Any

from backend.tools.base import Cancelled, Tool, ToolContext, Verification


def verify(tool: Tool, args: Any, output: Any, ctx: ToolContext) -> Verification:
    try:
        return tool.verify(args, output, ctx)
    except Cancelled:
        raise
    except Exception as e:
        return Verification.of(("The result could be checked", False, f"{type(e).__name__}: {e}"[:300]))


def summarize(steps: list[dict]) -> str:
    done = [s for s in steps if s["status"] == "SUCCEEDED"]
    skipped = [s for s in steps if s["status"] == "SKIPPED"]
    checks = sum(len((s["verification"] or {}).get("checks", [])) for s in done)
    text = f"{len(done)} step{'s' * (len(done) != 1)} finished and {checks} check{'s' * (checks != 1)} passed."
    return text + (f" {len(skipped)} skipped." if skipped else "")
