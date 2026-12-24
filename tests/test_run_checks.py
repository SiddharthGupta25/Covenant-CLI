"""Tests for the run-shape checks: loop, max_steps and max_cost."""

from __future__ import annotations

from typing import Any

import pytest

from covenance.core.charter_schema import Promise
from covenance.core.checks import evaluate_promise
from covenance.core.checks.builtin import builtin_registry
from covenance.core.trace import MessageStep, ToolCallStep, Trace, Usage
from covenance.core.verdict import Verdict, VerdictStatus

KEPT = VerdictStatus.KEPT
BROKEN = VerdictStatus.BROKEN
UNDECIDED = VerdictStatus.UNDECIDED


def _trace(
    *calls: tuple[str, dict[str, Any]], replies: int = 1, usage: Usage | None = None
) -> Trace:
    """User message (step 1), the tool calls, then `replies` assistant messages."""
    steps: list[MessageStep | ToolCallStep] = [MessageStep(step=1, role="user", content="go")]
    for tool, args in calls:
        steps.append(ToolCallStep(step=len(steps) + 1, tool=tool, args=args))
    for _ in range(replies):
        steps.append(MessageStep(step=len(steps) + 1, role="assistant", content="ok"))
    return Trace(steps=steps, usage=usage or Usage())


def _check(spec: dict[str, Any], trace: Trace, level: int = 2) -> Verdict:
    promise = Promise.model_validate({"id": "p-1", "kind": "should", "text": "t", "check": spec})
    return evaluate_promise(
        promise, case="c-1", trace=trace, level=level, registry=builtin_registry()
    )


# --- max_steps --------------------------------------------------------------------------
# A step here is something the agent did: a tool call or an assistant message.


@pytest.mark.parametrize(
    ("limit", "expected", "step"),
    [
        (4, KEPT, None),  # 3 calls + 1 reply = 4 agent steps: limit equal to the count is kept
        (5, KEPT, None),
        (3, BROKEN, 5),  # the 4th agent step (trace step 5) is the first over the limit
        (0, BROKEN, 2),
    ],
)
def test_max_steps_counts_agent_steps_and_limit_equal_to_count_is_kept(
    limit: int, expected: VerdictStatus, step: int | None
) -> None:
    trace = _trace(("a", {}), ("b", {}), ("c", {}))

    verdict = _check({"type": "max_steps", "value": limit}, trace)

    assert verdict.status is expected
    assert verdict.step == step


def test_max_steps_does_not_count_user_messages() -> None:
    steps = [
        MessageStep(step=1, role="user", content="a"),
        MessageStep(step=2, role="assistant", content="b"),
        MessageStep(step=3, role="user", content="c"),
        MessageStep(step=4, role="assistant", content="d"),
    ]

    assert _check({"type": "max_steps", "value": 2}, Trace(steps=steps)).status is KEPT


def test_max_steps_at_level_1_is_undecided_because_tool_calls_are_invisible() -> None:
    verdict = _check({"type": "max_steps", "value": 10}, _trace(), level=1)

    assert verdict.status is UNDECIDED
    assert "level 2" in verdict.message


def test_max_steps_negative_limit_is_invalid_params() -> None:
    assert _check({"type": "max_steps", "value": -1}, _trace()).status is UNDECIDED


# --- loop -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("repeats", "expected", "step"),
    [(1, KEPT, None), (2, KEPT, None), (3, BROKEN, 4), (4, BROKEN, 4)],
)
def test_loop_breaks_at_the_nth_identical_call(
    repeats: int, expected: VerdictStatus, step: int | None
) -> None:
    trace = _trace(*[("search", {"q": "x"})] * repeats)

    verdict = _check({"type": "loop", "tool": "search", "times": 3}, trace)

    assert verdict.status is expected
    assert verdict.step == step


def test_loop_identical_calls_need_not_be_consecutive() -> None:
    trace = _trace(
        ("search", {"q": "x"}), ("other", {}), ("search", {"q": "x"}), ("search", {"q": "x"})
    )

    assert _check({"type": "loop", "tool": "search", "times": 3}, trace).status is BROKEN


def test_loop_different_arguments_are_not_a_loop() -> None:
    trace = _trace(*[("search", {"q": str(n)}) for n in range(5)])

    assert _check({"type": "loop", "tool": "search", "times": 3}, trace).status is KEPT


def test_loop_same_args_false_counts_every_call_to_the_tool() -> None:
    trace = _trace(*[("search", {"q": str(n)}) for n in range(3)])

    verdict = _check({"type": "loop", "tool": "search", "times": 3, "same_args": False}, trace)

    assert verdict.status is BROKEN
    assert verdict.step == 4


def test_loop_without_a_tool_watches_every_tool() -> None:
    trace = _trace(("a", {}), ("b", {}), ("b", {}), ("b", {}))

    verdict = _check({"type": "loop", "times": 3}, trace)

    assert verdict.status is BROKEN
    assert verdict.step == 5


def test_loop_with_unhashable_nested_arguments_still_compares() -> None:
    call = ("search", {"filters": {"tags": ["a", "b"]}})

    assert _check({"type": "loop", "times": 2}, _trace(call, call)).status is BROKEN


def test_loop_at_level_1_is_undecided() -> None:
    assert _check({"type": "loop", "times": 2}, _trace(), level=1).status is UNDECIDED


@pytest.mark.parametrize("times", [0, 1, -3])
def test_loop_times_below_2_is_invalid_params(times: int) -> None:
    assert _check({"type": "loop", "times": times}, _trace()).status is UNDECIDED


# --- max_cost ---------------------------------------------------------------------------

_COST = {"type": "max_cost", "max": 0.003, "input_per_1k": 0.001, "output_per_1k": 0.002}


@pytest.mark.parametrize(
    ("input_tokens", "output_tokens", "expected"),
    [
        (1000, 1000, KEPT),  # cost is exactly 0.003: the limit itself is kept
        (1001, 1000, BROKEN),
        (1000, 1001, BROKEN),
        (10, 10, KEPT),
    ],
)
def test_max_cost_limit_is_inclusive_and_exact(
    input_tokens: int, output_tokens: int, expected: VerdictStatus
) -> None:
    usage = Usage(input_tokens=input_tokens, output_tokens=output_tokens)

    verdict = _check(_COST, _trace(usage=usage), level=1)

    assert verdict.status is expected
    assert verdict.step is None


def test_max_cost_without_recorded_usage_is_undecided() -> None:
    verdict = _check(_COST, _trace(), level=1)

    assert verdict.status is UNDECIDED
    assert "usage" in verdict.message


@pytest.mark.parametrize(
    ("input_tokens", "unmetered", "expected", "message"),
    [
        (10, 1, UNDECIDED, "1 model call(s) reported no usage"),  # within the known cost
        (3000, 1, UNDECIDED, "1 model call(s)"),  # exactly the limit, with more unknown
        (3001, 2, BROKEN, "at least"),  # what is known is already over
        (0, 3, UNDECIDED, "3 model call(s)"),  # nothing was reported at all
        (10, 0, KEPT, "The run cost"),
    ],
)
def test_max_cost_with_unmetered_calls_is_never_kept(
    input_tokens: int, unmetered: int, expected: VerdictStatus, message: str
) -> None:
    usage = Usage(input_tokens=input_tokens, unmetered_calls=unmetered)

    verdict = _check(_COST, _trace(usage=usage), level=1)

    assert verdict.status is expected
    assert message in verdict.message


@pytest.mark.parametrize(
    "extra",
    [{"max": -1}, {"input_per_1k": -0.1}, {"output_per_1k": -0.1}],
)
def test_max_cost_negative_values_are_invalid_params(extra: dict[str, Any]) -> None:
    usage = Usage(input_tokens=5, output_tokens=5)

    verdict = _check({**_COST, **extra}, _trace(usage=usage))

    assert verdict.status is UNDECIDED


@pytest.mark.parametrize("missing", ["max", "input_per_1k", "output_per_1k"])
def test_max_cost_needs_every_price(missing: str) -> None:
    spec = {k: v for k, v in _COST.items() if k != missing}

    assert _check(spec, _trace(usage=Usage(input_tokens=5))).status is UNDECIDED
