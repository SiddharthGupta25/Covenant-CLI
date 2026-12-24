"""Turn a promise's check into a verdict, applying the rules every check shares.

A verdict is `undecided`, never `kept`, when the check type is unknown, its
parameters are invalid, the connection level is too low, the trace is empty
or the check itself fails. A check that needs tool calls (`needs_tool_calls`) is also
`undecided` on a run that made none, because nothing was there to inspect.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from covenance.core.charter_schema import Promise
from covenance.core.checks.base import CheckContext
from covenance.core.checks.registry import CheckRegistry
from covenance.core.trace import ToolCallStep, Trace
from covenance.core.verdict import Verdict, undecided


def evaluate_promise(
    promise: Promise,
    *,
    case: str,
    trace: Trace,
    level: int,
    registry: CheckRegistry,
) -> Verdict:
    """Evaluate `promise.check` on `trace` and return its verdict.

    `level` is the connection level reached (1 answers, 2 traced, 3 controlled).
    A bad check does not raise: it gives an `undecided` verdict whose message
    says why.
    """
    spec = promise.check
    raw = spec.params

    def no_decision(message: str, inputs: dict[str, Any] = raw) -> Verdict:
        return undecided(
            promise=promise.id, case=case, check=spec.type, inputs=inputs, message=message
        )

    check = registry.get(spec.type)
    if check is None:
        reason = registry.unavailable_reason(spec.type)
        if reason is not None:
            return no_decision(f"Check '{spec.type}' could not be loaded: {reason}")
        return no_decision(f"Unknown check type '{spec.type}'.")
    if level < check.min_level:
        return no_decision(
            f"Check '{check.name}' needs connection level {check.min_level}; "
            f"this run reached level {level}."
        )
    if not trace.steps:
        return no_decision("No evidence: the trace has no steps.")
    try:
        params = check.params_model.model_validate(raw)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in e['loc']) or 'params'}: {e['msg']}"
            for e in error.errors()
        )
        return no_decision(f"Invalid parameters for check '{check.name}': {problems}")
    except Exception as error:  # noqa: BLE001 - a check's own validator may raise anything
        return no_decision(f"Check '{check.name}' failed: {type(error).__name__}: {error}")

    if check.needs_tool_calls and not any(isinstance(s, ToolCallStep) for s in trace.steps):
        return no_decision(
            "The run made no tool calls, so there is nothing to judge this promise by. "
            "If the agent meant to call a tool, it may not have reached the tool layer."
        )

    inputs = raw
    try:
        inputs = params.model_dump(mode="json", by_alias=True)
        outcome = check.evaluate(CheckContext(trace=trace, level=level), params)
        return Verdict(
            promise=promise.id,
            case=case,
            status=outcome.status,
            check=check.name,
            inputs=inputs,
            step=outcome.step,
            message=outcome.message,
        )
    except Exception as error:  # noqa: BLE001 - a plugin check may fail in any way; never a pass
        return no_decision(f"Check '{check.name}' failed: {type(error).__name__}: {error}", inputs)
