"""Workflow logic nodes. Comparison only: there is no expression evaluation."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from backend.tools.base import Model, Tool, ToolContext, ToolError, Verification


class ConditionIn(Model):
    left: Any
    operator: Literal["equals", "not_equals", "greater_than", "less_than", "contains", "is_empty", "is_not_empty"]
    right: Any = None


class ConditionOut(Model):
    result: bool


def _size(v: Any) -> Any:
    return len(v) if isinstance(v, list | dict) else v


def condition(a: ConditionIn, ctx: ToolContext) -> ConditionOut:
    left, right = a.left, a.right
    if a.operator in ("is_empty", "is_not_empty"):
        empty = left in (None, "", [], {}, 0)
        return ConditionOut(result=empty == (a.operator == "is_empty"))
    if a.operator == "contains":
        found = right in left if isinstance(left, list) else str(right).lower() in str(left).lower()
        return ConditionOut(result=found)
    if a.operator in ("greater_than", "less_than"):
        try:
            x, y = float(_size(left)), float(right)
        except (TypeError, ValueError) as e:
            raise ToolError(f"Cannot compare {left!r} with {right!r} as numbers.") from e
        return ConditionOut(result=x > y if a.operator == "greater_than" else x < y)
    return ConditionOut(result=(str(left).lower() == str(right).lower()) == (a.operator == "equals"))


class ApprovalIn(Model):
    message: str = Field("Continue this workflow?", max_length=500)


class ApprovalOut(Model):
    approved: bool


class VariableIn(Model):
    value: Any


class VariableOut(Model):
    value: Any


TOOLS = [
    Tool("control.condition", "Check a condition", "Compare two values and choose a branch.", ConditionIn, ConditionOut, "read", condition,
         lambda a, o, c: Verification.of(("A branch was chosen", True, str(o.result))), untrusted_ok=frozenset({"left", "right"}),
         trusted_fields=frozenset({"result"})),
    Tool("control.approval", "Ask for approval", "Pause until you approve.", ApprovalIn, ApprovalOut, "read",
         lambda a, c: ApprovalOut(approved=True), lambda a, o, c: Verification.of(("You approved", o.approved))),
    Tool("control.set_variable", "Set a value", "Store a value for later steps.", VariableIn, VariableOut, "read",
         lambda a, c: VariableOut(value=a.value), lambda a, o, c: Verification.of(("The value is stored", True)),
         untrusted_ok=frozenset({"value"})),
]
