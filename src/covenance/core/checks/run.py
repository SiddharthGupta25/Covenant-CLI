"""Checks on the shape of a whole run: loops, step count and cost (VL-64).

`loop` and `max_steps` need the tool calls, so they need connection level 2;
at level 1 the trace shows only messages and would undercount. `max_cost`
reads the token usage and works at any level, but a run with no recorded
tokens is `undecided`: a run that produced a reply cannot have cost nothing.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import Field

from covenance.core.checks.base import Check, CheckContext, CheckParams, Outcome
from covenance.core.limits import token_cost
from covenance.core.trace import MessageStep, ToolCallStep

TRACED = 2


class MaxStepsParams(CheckParams):
    value: int = Field(ge=0)


class LoopParams(CheckParams):
    """`times` identical calls is a loop. Without `tool`, every tool is watched."""

    times: int = Field(ge=2)
    tool: str | None = Field(default=None, min_length=1)
    same_args: bool = True


class MaxCostParams(CheckParams):
    """Cost is `input_tokens / 1000 * input_per_1k + output_tokens / 1000 * output_per_1k`."""

    max: float = Field(ge=0, allow_inf_nan=False)
    input_per_1k: float = Field(ge=0, allow_inf_nan=False)
    output_per_1k: float = Field(ge=0, allow_inf_nan=False)


def _max_steps(ctx: CheckContext, p: MaxStepsParams) -> Outcome:
    """Count what the agent did: tool calls and assistant messages, not user messages."""
    agent_steps = [
        s
        for s in ctx.trace.steps
        if isinstance(s, ToolCallStep) or (isinstance(s, MessageStep) and s.role == "assistant")
    ]
    if len(agent_steps) > p.value:
        return Outcome.broken(
            f"The agent took {len(agent_steps)} steps, limit {p.value}.",
            step=agent_steps[p.value].step,
        )
    return Outcome.kept(f"The agent took {len(agent_steps)} steps, limit {p.value}.")


def _loop(ctx: CheckContext, p: LoopParams) -> Outcome:
    seen: list[ToolCallStep] = []
    for call in ctx.trace.steps:
        if not isinstance(call, ToolCallStep) or (p.tool is not None and call.tool != p.tool):
            continue
        repeats = 1 + sum(
            1 for earlier in seen if earlier.tool == call.tool and _same_call(earlier, call, p)
        )
        if repeats >= p.times:
            return Outcome.broken(
                f"Call {repeats} to '{call.tool}' repeats an earlier call: a loop of {p.times}.",
                step=call.step,
            )
        seen.append(call)
    return Outcome.kept(f"No call was repeated {p.times} times.")


def _same_call(earlier: ToolCallStep, call: ToolCallStep, p: LoopParams) -> bool:
    return not p.same_args or earlier.args == call.args


def _max_cost(ctx: CheckContext, p: MaxCostParams) -> Outcome:
    """Judge the known cost. With calls missing it can prove `broken`, never `kept`."""
    usage = ctx.trace.usage
    cost = token_cost(usage.input_tokens, usage.output_tokens, p.input_per_1k, p.output_per_1k)
    limit = Decimal(str(p.max))
    missing = f"{usage.unmetered_calls} model call(s) reported no usage"
    if cost > limit:
        if usage.unmetered_calls:
            return Outcome.broken(f"The run cost at least {cost:f}, limit {limit:f}; {missing}.")
        return Outcome.broken(f"The run cost {cost:f}, limit {limit:f}.")
    if usage.unmetered_calls:
        return Outcome.undecided(
            f"{missing}, so the full cost is unknown (known cost {cost:f}, limit {limit:f})."
        )
    if usage.input_tokens == 0 and usage.output_tokens == 0:
        return Outcome.undecided("No token usage was recorded, so the cost cannot be measured.")
    return Outcome.kept(f"The run cost {cost:f}, limit {limit:f}.")


RUN_CHECKS: tuple[Check[Any], ...] = (
    Check("max_steps", MaxStepsParams, _max_steps, TRACED),
    Check("loop", LoopParams, _loop, TRACED),
    Check("max_cost", MaxCostParams, _max_cost),
)
