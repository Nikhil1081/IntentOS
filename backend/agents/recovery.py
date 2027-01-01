"""Recovery Agent: decides, with fixed rules, whether a failed step may be tried again."""

from __future__ import annotations

from dataclasses import dataclass

from backend.policies.engine import PolicyError
from backend.tools.base import Cancelled, Tool, ToolError

MAX_ATTEMPTS = 3


@dataclass
class Remedy:
    retry: bool
    delay: float
    message: str
    code: str


def diagnose(tool: Tool, error: BaseException, attempt: int) -> Remedy:
    if isinstance(error, PolicyError):
        return Remedy(False, 0, str(error), "not_permitted")
    if isinstance(error, TimeoutError):
        return Remedy(False, 0, f"{tool.title} took longer than {tool.timeout:g} seconds and was stopped.", "timeout")
    transient = (isinstance(error, ToolError) and error.transient) or (
        isinstance(error, OSError) and not isinstance(error, FileNotFoundError | NotADirectoryError | FileExistsError))
    message = str(error) if isinstance(error, ToolError) else (
        f"{error.strerror or error}: {getattr(error, 'filename', '') or ''}".rstrip(": ") if isinstance(error, OSError)
        else f"Unexpected problem in {tool.title} ({type(error).__name__}).")
    # Repeating a step that is not idempotent could do it twice, so only the user may decide that.
    retry = transient and tool.idempotent and attempt < MAX_ATTEMPTS and not isinstance(error, Cancelled)
    return Remedy(retry, 0.5 * 2 ** (attempt - 1), message, "temporary" if transient else "failed")
