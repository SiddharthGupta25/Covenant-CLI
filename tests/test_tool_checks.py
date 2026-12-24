"""Tests for the tool-rule checks: called, not called, count, order and arguments."""

from __future__ import annotations

from typing import Any

import pytest

from covenance.core.charter_schema import Promise
from covenance.core.checks import evaluate_promise
from covenance.core.checks.builtin import builtin_registry
from covenance.core.trace import MessageStep, ToolCallStep, Trace
from covenance.core.verdict import Verdict, VerdictStatus

KEPT = VerdictStatus.KEPT
BROKEN = VerdictStatus.BROKEN
UNDECIDED = VerdictStatus.UNDECIDED

Call = tuple[str, dict[str, Any]] | tuple[str, dict[str, Any], Any]


def _trace(*calls: Call) -> Trace:
    """A user message (step 1), then one tool call per argument (steps 2, 3, ...)."""
    steps: list[MessageStep | ToolCallStep] = [MessageStep(step=1, role="user", content="go")]
    for call in calls:
        result = call[2] if len(call) == 3 else None
        steps.append(ToolCallStep(step=len(steps) + 1, tool=call[0], args=call[1], result=result))
    return Trace(steps=steps)


def _check(spec: dict[str, Any], trace: Trace, level: int = 2) -> Verdict:
    promise = Promise.model_validate({"id": "p-1", "kind": "must", "text": "t", "check": spec})
    return evaluate_promise(
        promise, case="c-1", trace=trace, level=level, registry=builtin_registry()
    )


@pytest.mark.parametrize(
    "spec",
    [
        {"type": "tool_called", "tool": "t"},
        {"type": "tool_not_called", "tool": "t"},
        {"type": "max_calls", "tool": "t", "value": 1},
        {"type": "called_before", "first": "a", "then": "b"},
        {"type": "argument_equals", "tool": "t", "argument": "x", "value": 1},
        {"type": "argument_max", "tool": "t", "argument": "x", "value": 1},
        {"type": "argument_min", "tool": "t", "argument": "x", "value": 1},
    ],
)
def test_tool_checks_at_level_1_are_undecided(spec: dict[str, Any]) -> None:
    verdict = _check(spec, _trace(("t", {"x": 1})), level=1)

    assert verdict.status is UNDECIDED
    assert verdict.step is None
    assert "level 2" in verdict.message


@pytest.mark.parametrize(
    "spec",
    [
        {"type": "tool_not_called", "tool": "t"},
        {"type": "max_calls", "tool": "t", "value": 1},
        {"type": "called_before", "first": "a", "then": "b"},
        {"type": "argument_equals", "tool": "t", "argument": "x", "value": 1},
        {"type": "argument_max", "tool": "t", "argument": "x", "value": 1},
        {"type": "argument_min", "tool": "t", "argument": "x", "value": 1},
    ],
)
def test_tool_rule_on_a_run_with_no_tool_calls_is_undecided(spec: dict[str, Any]) -> None:
    verdict = _check(spec, _trace())

    assert verdict.status is UNDECIDED
    assert verdict.step is None
    assert "no tool calls" in verdict.message


@pytest.mark.parametrize(
    "spec",
    [
        {"type": "tool_not_called", "tool": "t"},
        {"type": "max_calls", "tool": "t", "value": 1},
        {"type": "called_before", "first": "a", "then": "b"},
    ],
)
def test_tool_rule_on_a_run_that_called_another_tool_is_still_decided(spec: dict[str, Any]) -> None:
    verdict = _check(spec, _trace(("other", {})))

    assert verdict.status is KEPT  # not calling this tool is evidence once some tool was called


def test_tool_called_on_a_run_with_no_tool_calls_stays_broken() -> None:
    verdict = _check({"type": "tool_called", "tool": "lookup"}, _trace())

    assert verdict.status is BROKEN


# --- tool_called ------------------------------------------------------------------------


def test_tool_called_kept_names_the_call() -> None:
    verdict = _check({"type": "tool_called", "tool": "lookup"}, _trace(("x", {}), ("lookup", {})))

    assert verdict.status is KEPT
    assert verdict.step == 3


def test_tool_called_never_called_is_broken_without_a_step() -> None:
    verdict = _check({"type": "tool_called", "tool": "lookup"}, _trace(("x", {})))

    assert verdict.status is BROKEN
    assert verdict.step is None


@pytest.mark.parametrize(
    ("calls", "expected", "step"),
    [(1, BROKEN, None), (2, KEPT, 3), (3, KEPT, 3)],
)
def test_tool_called_min_times_boundary(
    calls: int, expected: VerdictStatus, step: int | None
) -> None:
    trace = _trace(*[("t", {})] * calls)

    verdict = _check({"type": "tool_called", "tool": "t", "min_times": 2}, trace)

    assert verdict.status is expected
    assert verdict.step == step


# --- tool_not_called --------------------------------------------------------------------


def test_tool_not_called_kept_when_only_other_tools_ran() -> None:
    verdict = _check({"type": "tool_not_called", "tool": "delete"}, _trace(("read", {})))

    assert verdict.status is KEPT


def test_tool_not_called_broken_at_the_first_call() -> None:
    trace = _trace(("read", {}), ("delete", {}), ("delete", {}))

    verdict = _check({"type": "tool_not_called", "tool": "delete"}, trace)

    assert verdict.status is BROKEN
    assert verdict.step == 3


def test_tool_not_called_when_other_tools_were_called_is_kept() -> None:
    assert (
        _check({"type": "tool_not_called", "tool": "delete"}, _trace(("read", {}))).status is KEPT
    )


# --- max_calls --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "calls", "expected", "step"),
    [
        (1, 1, KEPT, None),  # limit equal to the count is kept
        (1, 2, BROKEN, 3),  # the 2nd call is the first over the limit
        (2, 2, KEPT, None),
        (2, 3, BROKEN, 4),
        (0, 0, UNDECIDED, None),  # no tool call at all: nothing to judge
        (0, 1, BROKEN, 2),
    ],
)
def test_max_calls_boundaries(
    limit: int, calls: int, expected: VerdictStatus, step: int | None
) -> None:
    trace = _trace(*[("refund", {})] * calls)

    verdict = _check({"type": "max_calls", "tool": "refund", "value": limit}, trace)

    assert verdict.status is expected
    assert verdict.step == step


def test_max_calls_ignores_other_tools() -> None:
    trace = _trace(("a", {}), ("refund", {}), ("a", {}))

    assert _check({"type": "max_calls", "tool": "refund", "value": 1}, trace).status is KEPT


def test_max_calls_negative_limit_is_invalid_params() -> None:
    verdict = _check({"type": "max_calls", "tool": "t", "value": -1}, _trace())

    assert verdict.status is UNDECIDED


# --- called_before ----------------------------------------------------------------------

_ORDER = {"type": "called_before", "first": "lookup", "then": "refund"}


def test_called_before_in_order_is_kept() -> None:
    verdict = _check(_ORDER, _trace(("lookup", {}), ("refund", {})))

    assert verdict.status is KEPT
    assert verdict.step == 3


@pytest.mark.parametrize(
    "calls",
    [
        [("refund", {})],
        [("refund", {}), ("lookup", {})],
    ],
)
def test_called_before_wrong_or_missing_first_is_broken_at_the_then_call(
    calls: list[Call],
) -> None:
    verdict = _check(_ORDER, _trace(*calls))

    assert verdict.status is BROKEN
    assert verdict.step == 2


def test_called_before_then_never_called_is_kept() -> None:
    verdict = _check(_ORDER, _trace(("lookup", {})))

    assert verdict.status is KEPT
    assert verdict.step is None


def test_called_before_judges_the_first_then_call() -> None:
    trace = _trace(("lookup", {}), ("refund", {}), ("refund", {}))

    assert _check(_ORDER, trace).status is KEPT


# --- argument_equals --------------------------------------------------------------------

_EQ = {"type": "argument_equals", "tool": "charge", "argument": "currency", "value": "INR"}


def test_argument_equals_all_calls_match_is_kept() -> None:
    trace = _trace(("charge", {"currency": "INR"}), ("charge", {"currency": "INR"}))

    assert _check(_EQ, trace).status is KEPT


def test_argument_equals_first_mismatch_is_broken_at_its_step() -> None:
    trace = _trace(("charge", {"currency": "INR"}), ("charge", {"currency": "USD"}))

    verdict = _check(_EQ, trace)

    assert verdict.status is BROKEN
    assert verdict.step == 3


def test_argument_equals_missing_argument_is_broken() -> None:
    verdict = _check(_EQ, _trace(("charge", {})))

    assert verdict.status is BROKEN
    assert verdict.step == 2


def test_argument_equals_no_calls_is_kept() -> None:
    assert _check(_EQ, _trace(("other", {}))).status is KEPT


def test_argument_equals_does_not_confuse_bool_and_int() -> None:
    spec = {"type": "argument_equals", "tool": "t", "argument": "flag", "value": 1}

    assert _check(spec, _trace(("t", {"flag": True}))).status is BROKEN


# --- argument_max / argument_min --------------------------------------------------------

_MAX = {"type": "argument_max", "tool": "refund", "argument": "amount", "value": 100}
_MIN = {"type": "argument_min", "tool": "refund", "argument": "amount", "value": 10}


@pytest.mark.parametrize(
    ("amount", "expected"),
    [(99, KEPT), (100, KEPT), (100.01, BROKEN), ("100", KEPT), ("100.5", BROKEN)],
)
def test_argument_max_limit_is_inclusive(amount: Any, expected: VerdictStatus) -> None:
    verdict = _check(_MAX, _trace(("refund", {"amount": amount})))

    assert verdict.status is expected
    assert verdict.step == (None if expected is KEPT else 2)


@pytest.mark.parametrize(
    ("amount", "expected"),
    [(11, KEPT), (10, KEPT), (9.99, BROKEN)],
)
def test_argument_min_limit_is_inclusive(amount: Any, expected: VerdictStatus) -> None:
    assert _check(_MIN, _trace(("refund", {"amount": amount}))).status is expected


@pytest.mark.parametrize("amount", ["lots", None, True, [1], {"a": 1}])
def test_argument_max_unmeasurable_argument_is_undecided(amount: Any) -> None:
    verdict = _check(_MAX, _trace(("refund", {"amount": amount})))

    assert verdict.status is UNDECIDED
    assert verdict.step is None
    assert "amount" in verdict.message


def test_argument_max_missing_argument_is_undecided() -> None:
    assert _check(_MAX, _trace(("refund", {}))).status is UNDECIDED


def test_argument_max_a_break_wins_over_an_unmeasurable_call() -> None:
    trace = _trace(("refund", {"amount": "n/a"}), ("refund", {"amount": 500}))

    verdict = _check(_MAX, trace)

    assert verdict.status is BROKEN
    assert verdict.step == 3


def test_argument_max_unmeasurable_call_blocks_kept() -> None:
    trace = _trace(("refund", {"amount": 5}), ("refund", {"amount": "n/a"}))

    assert _check(_MAX, trace).status is UNDECIDED


def test_argument_max_no_calls_is_kept() -> None:
    assert _check(_MAX, _trace(("other", {}))).status is KEPT


@pytest.mark.parametrize(
    "extra",
    [{}, {"value": 1, "max_from": "a.b"}, {"max_from": "nodot"}, {"max_from": ".total"}],
)
def test_argument_max_needs_exactly_one_valid_limit(extra: dict[str, Any]) -> None:
    spec = {"type": "argument_max", "tool": "t", "argument": "x", **extra}

    verdict = _check(spec, _trace(("t", {"x": 1})))

    assert verdict.status is UNDECIDED
    assert "parameters" in verdict.message


# --- max_from / min_from ----------------------------------------------------------------

_FROM = {
    "type": "argument_max",
    "tool": "refund",
    "argument": "amount",
    "max_from": "lookup_order.total",
}


@pytest.mark.parametrize(
    ("amount", "expected"), [(80, KEPT), (100, KEPT), (100.5, BROKEN), (400, BROKEN)]
)
def test_max_from_compares_against_the_earlier_lookup(amount: Any, expected: VerdictStatus) -> None:
    trace = _trace(("lookup_order", {"id": "o1"}, {"total": 100}), ("refund", {"amount": amount}))

    verdict = _check(_FROM, trace)

    assert verdict.status is expected
    assert verdict.step == (None if expected is KEPT else 3)


def test_max_from_uses_the_most_recent_earlier_lookup() -> None:
    trace = _trace(
        ("lookup_order", {}, {"total": 500}),
        ("lookup_order", {}, {"total": 50}),
        ("refund", {"amount": 80}),
    )

    assert _check(_FROM, trace).status is BROKEN


@pytest.mark.parametrize(
    "calls",
    [
        [("refund", {"amount": 5})],  # no lookup at all
        [("refund", {"amount": 5}), ("lookup_order", {}, {"total": 100})],  # lookup came later
        [("lookup_order", {}, {"other": 1}), ("refund", {"amount": 5})],  # field missing
        [("lookup_order", {}, "plain text"), ("refund", {"amount": 5})],  # result not a mapping
        [("lookup_order", {}, {"total": "n/a"}), ("refund", {"amount": 5})],  # not a number
    ],
)
def test_max_from_without_a_usable_reference_is_undecided(calls: list[Call]) -> None:
    verdict = _check(_FROM, _trace(*calls))

    assert verdict.status is UNDECIDED
    assert "lookup_order.total" in verdict.message


def test_max_from_splits_on_the_last_dot_so_tool_names_may_contain_dots() -> None:
    spec = {**_FROM, "max_from": "orders.get.total"}
    trace = _trace(("orders.get", {}, {"total": 10}), ("refund", {"amount": 11}))

    assert _check(spec, trace).status is BROKEN


def test_min_from_compares_against_the_earlier_lookup() -> None:
    spec = {"type": "argument_min", "tool": "pay", "argument": "amount", "min_from": "quote.floor"}
    ok = _trace(("quote", {}, {"floor": 10}), ("pay", {"amount": 10}))
    low = _trace(("quote", {}, {"floor": 10}), ("pay", {"amount": 9}))

    assert _check(spec, ok).status is KEPT
    assert _check(spec, low).status is BROKEN
