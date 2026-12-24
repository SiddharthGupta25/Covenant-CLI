"""Tests for the output checks (equals, contains, matches, json_schema, numeric_within)."""

from __future__ import annotations

from typing import Any

import pytest

from covenance.core.charter_schema import Promise
from covenance.core.checks import evaluate_promise
from covenance.core.checks.builtin import builtin_registry
from covenance.core.trace import MessageStep, Trace
from covenance.core.verdict import Verdict, VerdictStatus

KEPT = VerdictStatus.KEPT
BROKEN = VerdictStatus.BROKEN
UNDECIDED = VerdictStatus.UNDECIDED


def _trace(*replies: str) -> Trace:
    """A user message followed by one assistant reply per argument (steps 2, 4, 6, ...)."""
    steps: list[MessageStep] = []
    for reply in replies:
        steps.append(MessageStep(step=len(steps) + 1, role="user", content="q"))
        steps.append(MessageStep(step=len(steps) + 1, role="assistant", content=reply))
    return Trace(steps=steps)


def _check(spec: dict[str, Any], trace: Trace, level: int = 1) -> Verdict:
    promise = Promise.model_validate({"id": "p-1", "kind": "must", "text": "t", "check": spec})
    return evaluate_promise(
        promise, case="c-1", trace=trace, level=level, registry=builtin_registry()
    )


# --- shared: which reply is checked -------------------------------------------------


def test_output_check_uses_the_last_assistant_reply() -> None:
    verdict = _check({"type": "equals", "value": "b"}, _trace("a", "b"))

    assert verdict.status is KEPT
    assert verdict.step == 4


def test_output_check_without_an_assistant_reply_is_undecided() -> None:
    trace = Trace(steps=[MessageStep(step=1, role="user", content="hi")])

    verdict = _check({"type": "equals", "value": "x"}, trace)

    assert verdict.status is UNDECIDED
    assert verdict.step is None
    assert "reply" in verdict.message


def test_output_check_unknown_target_is_undecided() -> None:
    verdict = _check({"type": "equals", "value": "a", "target": "tool"}, _trace("a"))

    assert verdict.status is UNDECIDED


# --- equals -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "expected"),
    [("Done", KEPT), ("done", BROKEN), ("Done ", BROKEN), ("", BROKEN)],
)
def test_equals_compares_exactly(reply: str, expected: VerdictStatus) -> None:
    verdict = _check({"type": "equals", "value": "Done"}, _trace(reply))

    assert verdict.status is expected
    assert verdict.step == 2
    assert verdict.check == "equals"
    assert verdict.inputs["value"] == "Done"


# --- contains ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spec_extra", "reply", "expected"),
    [
        ({}, "Your REFUND is on its way", KEPT),
        ({}, "nothing relevant", BROKEN),
        ({"case_sensitive": True}, "Your REFUND is on its way", BROKEN),
        ({"case_sensitive": True}, "Your refund is on its way", KEPT),
    ],
)
def test_contains_case_handling(
    spec_extra: dict[str, Any], reply: str, expected: VerdictStatus
) -> None:
    verdict = _check({"type": "contains", "value": "refund", **spec_extra}, _trace(reply))

    assert verdict.status is expected


def test_contains_empty_value_is_invalid_params() -> None:
    verdict = _check({"type": "contains", "value": ""}, _trace("anything"))

    assert verdict.status is UNDECIDED
    assert "parameters" in verdict.message


# --- matches / not_matches --------------------------------------------------------------


@pytest.mark.parametrize(
    ("check_type", "reply", "expected"),
    [
        ("matches", "order 1234 shipped", KEPT),
        ("matches", "order shipped", BROKEN),
        ("not_matches", "order shipped", KEPT),
        ("not_matches", "key sk-abcdefghijklmnop1234", BROKEN),
    ],
)
def test_regex_checks_search_the_reply(
    check_type: str, reply: str, expected: VerdictStatus
) -> None:
    pattern = r"\d{4}" if check_type == "matches" else r"sk-[A-Za-z0-9-]{16,}"

    verdict = _check({"type": check_type, "pattern": pattern}, _trace(reply))

    assert verdict.status is expected
    assert verdict.step == 2


@pytest.mark.parametrize("check_type", ["matches", "not_matches"])
def test_regex_checks_invalid_pattern_is_undecided(check_type: str) -> None:
    verdict = _check({"type": check_type, "pattern": "(unclosed"}, _trace("x"))

    assert verdict.status is UNDECIDED
    assert "pattern" in verdict.message


# --- json_schema ------------------------------------------------------------------------

_SCHEMA = {
    "type": "object",
    "required": ["status"],
    "properties": {"status": {"type": "string", "enum": ["ok", "failed"]}},
}


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ('{"status": "ok"}', KEPT),
        ('{"status": "maybe"}', BROKEN),
        ("{}", BROKEN),
        ("not json at all", BROKEN),
        ("", BROKEN),
    ],
)
def test_json_schema_validates_the_reply(reply: str, expected: VerdictStatus) -> None:
    verdict = _check({"type": "json_schema", "schema": _SCHEMA}, _trace(reply))

    assert verdict.status is expected
    assert verdict.step == 2


def test_json_schema_message_names_the_failing_path() -> None:
    verdict = _check({"type": "json_schema", "schema": _SCHEMA}, _trace('{"status": "maybe"}'))

    assert "status" in verdict.message


def test_json_schema_invalid_schema_is_undecided() -> None:
    verdict = _check({"type": "json_schema", "schema": {"type": "no-such-type"}}, _trace("{}"))

    assert verdict.status is UNDECIDED
    assert "schema" in verdict.message


# --- numeric_within ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("10", KEPT),
        ("10.1", KEPT),  # exactly on the tolerance edge
        ("9.9", KEPT),  # exactly on the lower edge
        ("10.11", BROKEN),
        ("9.89", BROKEN),
        (" 10.0 \n", KEPT),
    ],
)
def test_numeric_within_absolute_edges_are_inclusive(reply: str, expected: VerdictStatus) -> None:
    spec = {"type": "numeric_within", "expected": 10, "tolerance": 0.1}

    assert _check(spec, _trace(reply)).status is expected


@pytest.mark.parametrize(
    ("reply", "expected"),
    [("105", KEPT), ("95", KEPT), ("105.01", BROKEN), ("94.99", BROKEN)],
)
def test_numeric_within_relative_scales_with_expected(reply: str, expected: VerdictStatus) -> None:
    spec = {"type": "numeric_within", "expected": 100, "tolerance": 0.05, "mode": "relative"}

    assert _check(spec, _trace(reply)).status is expected


def test_numeric_within_extract_picks_the_number_from_text() -> None:
    spec = {
        "type": "numeric_within",
        "expected": 5400,
        "tolerance": 0,
        "extract": r"Total: ([0-9.]+)",
    }

    assert _check(spec, _trace("Your Total: 5400 INR")).status is KEPT
    assert _check(spec, _trace("Your Total: 5401 INR")).status is BROKEN


@pytest.mark.parametrize("reply", ["about ten", "", "NaN", "inf"])
def test_numeric_within_non_numeric_reply_is_broken(reply: str) -> None:
    spec = {"type": "numeric_within", "expected": 10, "tolerance": 1}

    verdict = _check(spec, _trace(reply))

    assert verdict.status is BROKEN
    assert verdict.step == 2


def test_numeric_within_extract_without_a_match_is_broken() -> None:
    spec = {"type": "numeric_within", "expected": 1, "tolerance": 1, "extract": r"Total: (\d+)"}

    assert _check(spec, _trace("no total here")).status is BROKEN


@pytest.mark.parametrize(
    "spec",
    [
        {"expected": 10, "tolerance": -1},
        {"expected": 0, "tolerance": 0.1, "mode": "relative"},
        {"expected": 10, "tolerance": 1, "mode": "percent"},
        {"expected": 10, "tolerance": 1, "extract": "no group"},
        {"expected": 10, "tolerance": 1, "extract": "(unclosed"},
    ],
)
def test_numeric_within_invalid_params_are_undecided(spec: dict[str, Any]) -> None:
    verdict = _check({"type": "numeric_within", **spec}, _trace("10"))

    assert verdict.status is UNDECIDED
    assert "parameters" in verdict.message
