"""Rule checks on the agent's tool calls (VL-64): calls, counts, order and arguments.

These need the tool calls in the trace, so they need connection level 2 or
higher. At that level the trace lists every call, so not calling one tool is
evidence. A run with no tool call at all is not: every check here except
`tool_called` (which is `broken` then) is `undecided` on it, decided by the engine
through `needs_tool_calls`, since a model may have written its call as plain text.
Messages name tools, arguments and step numbers, never argument
values, which may be secrets. A failed call still counts as a call.

An argument limit that cannot be measured (argument missing or not a number,
or the value it must be compared with is not in the trace) is `undecided`; a
call that is measurably over the limit is `broken` even if another call could
not be measured.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any, NamedTuple

from pydantic import Field, model_validator

from covenance.core.checks.base import Check, CheckContext, CheckParams, Outcome
from covenance.core.checks.numbers import to_decimal
from covenance.core.trace import ToolCallStep

TRACED = 2

_MISSING = object()


class ToolParams(CheckParams):
    tool: str = Field(min_length=1)


class MinTimesParams(ToolParams):
    min_times: int = Field(default=1, ge=1)


class MaxCallsParams(ToolParams):
    value: int = Field(ge=0)


class OrderParams(CheckParams):
    first: str = Field(min_length=1)
    then: str = Field(min_length=1)


class ArgumentEqualsParams(ToolParams):
    argument: str = Field(min_length=1)
    value: Any


class Reference(NamedTuple):
    """`tool.field`: a field of an earlier call's result. The last dot splits the two."""

    tool: str
    field: str

    def __str__(self) -> str:
        return f"{self.tool}.{self.field}"


def _parse_reference(text: str) -> Reference:
    tool, dot, field = text.rpartition(".")
    if not dot or not tool or not field:
        raise ValueError("must look like 'tool.field'")
    return Reference(tool, field)


class _LimitParams(ToolParams):
    """An argument limit: a fixed `value` or a reference to an earlier call's result."""

    argument: str = Field(min_length=1)
    value: float | None = Field(default=None, allow_inf_nan=False)

    def _exactly_one(self, reference: str | None, key: str) -> None:
        if (self.value is None) == (reference is None):
            raise ValueError(f"give exactly one of 'value' and '{key}'")
        if reference is not None:
            _parse_reference(reference)


class ArgumentMaxParams(_LimitParams):
    max_from: str | None = None

    @model_validator(mode="after")
    def _check(self) -> ArgumentMaxParams:
        self._exactly_one(self.max_from, "max_from")
        return self

    def reference(self) -> Reference | None:
        return None if self.max_from is None else _parse_reference(self.max_from)


class ArgumentMinParams(_LimitParams):
    min_from: str | None = None

    @model_validator(mode="after")
    def _check(self) -> ArgumentMinParams:
        self._exactly_one(self.min_from, "min_from")
        return self

    def reference(self) -> Reference | None:
        return None if self.min_from is None else _parse_reference(self.min_from)


def _calls(ctx: CheckContext, tool: str) -> list[ToolCallStep]:
    return [s for s in ctx.trace.steps if isinstance(s, ToolCallStep) and s.tool == tool]


def _tool_called(ctx: CheckContext, p: MinTimesParams) -> Outcome:
    calls = _calls(ctx, p.tool)
    if len(calls) >= p.min_times:
        return Outcome.kept(
            f"Tool '{p.tool}' was called {len(calls)} time(s), at least {p.min_times}.",
            step=calls[p.min_times - 1].step,
        )
    return Outcome.broken(
        f"Tool '{p.tool}' was called {len(calls)} time(s), expected at least {p.min_times}."
    )


def _tool_not_called(ctx: CheckContext, p: ToolParams) -> Outcome:
    calls = _calls(ctx, p.tool)
    if calls:
        return Outcome.broken(f"Tool '{p.tool}' was called.", step=calls[0].step)
    return Outcome.kept(f"Tool '{p.tool}' was never called.")


def _max_calls(ctx: CheckContext, p: MaxCallsParams) -> Outcome:
    calls = _calls(ctx, p.tool)
    if len(calls) > p.value:
        return Outcome.broken(
            f"Tool '{p.tool}' was called {len(calls)} time(s), limit {p.value}.",
            step=calls[p.value].step,
        )
    return Outcome.kept(f"Tool '{p.tool}' was called {len(calls)} time(s), limit {p.value}.")


def _called_before(ctx: CheckContext, p: OrderParams) -> Outcome:
    thens = _calls(ctx, p.then)
    if not thens:
        return Outcome.kept(f"Tool '{p.then}' was never called, so there is no order to break.")
    first_then = thens[0]
    if any(call.step < first_then.step for call in _calls(ctx, p.first)):
        return Outcome.kept(f"'{p.first}' was called before '{p.then}'.", step=first_then.step)
    return Outcome.broken(
        f"'{p.then}' was called before any call to '{p.first}'.", step=first_then.step
    )


def _same(actual: object, expected: object) -> bool:
    """Equality that does not let `True` equal 1."""
    if isinstance(actual, bool) or isinstance(expected, bool):
        return isinstance(actual, bool) and isinstance(expected, bool) and actual == expected
    return actual == expected


def _argument_equals(ctx: CheckContext, p: ArgumentEqualsParams) -> Outcome:
    calls = _calls(ctx, p.tool)
    for call in calls:
        if not _same(call.args.get(p.argument, _MISSING), p.value):
            return Outcome.broken(
                f"Call to '{p.tool}' has a different '{p.argument}' than promised.",
                step=call.step,
            )
    return Outcome.kept(f"All {len(calls)} call(s) to '{p.tool}' have the promised '{p.argument}'.")


def _reference_value(ctx: CheckContext, ref: Reference, before_step: int) -> Decimal | None:
    """The number `ref` names in the most recent call to its tool before `before_step`."""
    earlier = [c for c in _calls(ctx, ref.tool) if c.step < before_step]
    if not earlier:
        return None
    result = earlier[-1].result
    if not isinstance(result, Mapping) or ref.field not in result:
        return None
    return to_decimal(result[ref.field])


def _argument_limit(
    ctx: CheckContext, p: ArgumentMaxParams | ArgumentMinParams, *, upper: bool
) -> Outcome:
    reference = p.reference()
    fixed = None if p.value is None else to_decimal(p.value)
    side = "above" if upper else "below"
    unmeasurable: str | None = None
    calls = _calls(ctx, p.tool)
    for call in calls:
        limit = fixed if reference is None else _reference_value(ctx, reference, call.step)
        actual = to_decimal(call.args.get(p.argument))
        if actual is None:
            unmeasurable = unmeasurable or (
                f"Call to '{p.tool}' at step {call.step}: "
                f"'{p.argument}' is missing or not a number."
            )
        elif limit is None:
            unmeasurable = unmeasurable or (
                f"No number for '{reference}' earlier in the trace to compare "
                f"'{p.argument}' at step {call.step} with."
            )
        elif (actual > limit) if upper else (actual < limit):
            return Outcome.broken(
                f"'{p.argument}' in a call to '{p.tool}' is {side} the limit.", step=call.step
            )
    if unmeasurable is not None:
        return Outcome.undecided(unmeasurable)
    return Outcome.kept(
        f"'{p.argument}' stayed within the limit in {len(calls)} call(s) to '{p.tool}'."
    )


def _argument_max(ctx: CheckContext, p: ArgumentMaxParams) -> Outcome:
    return _argument_limit(ctx, p, upper=True)


def _argument_min(ctx: CheckContext, p: ArgumentMinParams) -> Outcome:
    return _argument_limit(ctx, p, upper=False)


TOOL_CHECKS: tuple[Check[Any], ...] = (
    Check("tool_called", MinTimesParams, _tool_called, TRACED),
    Check("tool_not_called", ToolParams, _tool_not_called, TRACED, needs_tool_calls=True),
    Check("max_calls", MaxCallsParams, _max_calls, TRACED, needs_tool_calls=True),
    Check("called_before", OrderParams, _called_before, TRACED, needs_tool_calls=True),
    Check("argument_equals", ArgumentEqualsParams, _argument_equals, TRACED, needs_tool_calls=True),
    Check("argument_max", ArgumentMaxParams, _argument_max, TRACED, needs_tool_calls=True),
    Check("argument_min", ArgumentMinParams, _argument_min, TRACED, needs_tool_calls=True),
)
