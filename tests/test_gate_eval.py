"""Unit tests for gate evaluation (VL-79, #30)."""

from __future__ import annotations

import pytest

from covenance.core.charter_schema import PromiseKind
from covenance.core.gate_eval import PromiseOutcome, evaluate_gate, nothing_to_measure
from covenance.core.gate_schema import Gate
from covenance.core.validation import validate_model
from covenance.core.verdict import Verdict, VerdictStatus
from covenance.core.yaml_loader import load_yaml_text

K, B, U = VerdictStatus.KEPT, VerdictStatus.BROKEN, VerdictStatus.UNDECIDED


def _gate(*rules: str) -> Gate:
    text = "version: 1\nparameters:\n" + "".join(f"  {rule}\n" for rule in rules)
    return validate_model(load_yaml_text(text, "gate.yaml"), Gate, {1})


def _outcomes(kind: PromiseKind, *statuses: VerdictStatus | None) -> list[PromiseOutcome]:
    return [
        PromiseOutcome(f"{kind}-{i}".replace("_", "-"), kind, s, 1) for i, s in enumerate(statuses)
    ]


def _verdicts(*statuses: VerdictStatus) -> list[Verdict]:
    return [
        Verdict(promise="p-1", case=f"c-{i}", status=s, check="equals", message="m")
        for i, s in enumerate(statuses)
    ]


@pytest.mark.parametrize(
    ("rule", "kind", "statuses", "expected"),
    [
        ("never_broken: {max: 0}", "must_never", [K, K], K),
        ("never_broken: {max: 0}", "must_never", [K, B], B),
        ("never_broken: {max: 0}", "must_never", [K, U], U),
        ("never_broken: {max: 0}", "must_never", [B, U], B),
        ("never_broken: {max: 1}", "must_never", [B, U], U),
        ("never_broken: {max: 1}", "must_never", [B, K], K),
        ("must_kept_rate: {min: 1.0}", "must", [K, K], K),
        ("must_kept_rate: {min: 1.0}", "must", [K, B], B),
        ("must_kept_rate: {min: 1.0}", "must", [K, U], U),
        ("must_kept_rate: {min: 0.5}", "must", [K, B], K),
        ("must_kept_rate: {min: 0.5}", "must", [B, U], U),
        ("must_kept_rate: {min: 0.9}", "must", [B, B, U], B),
        ("should_kept_rate: {min: 0.9}", "should", [K] * 9 + [B], K),
        ("should_kept_rate: {min: 0.9}", "should", [K] * 8 + [B, B], B),
    ],
)
def test_evaluate_gate_promise_rules_follow_limit_and_undecided_range(
    rule: str, kind: PromiseKind, statuses: list[VerdictStatus], expected: VerdictStatus
) -> None:
    gate = _gate(rule)

    result = evaluate_gate(gate, _outcomes(kind, *statuses), [])

    assert result.rules[0].status is expected


@pytest.mark.parametrize(
    "rule",
    [
        "never_broken: {max: 0}",
        "must_kept_rate: {min: 1.0}",
        "should_kept_rate: {min: 0.9}",
        "undecided_rate: {max: 0.05}",
    ],
)
def test_evaluate_gate_empty_data_is_undecided_never_a_pass(rule: str) -> None:
    result = evaluate_gate(_gate(rule), [], [])

    assert result.rules[0].status is U
    assert result.rules[0].samples == 0
    assert result.hold_undecided
    assert not result.hold_failed


def test_evaluate_gate_should_rate_without_should_promises_is_undecided() -> None:
    outcomes = _outcomes("must", K, K)

    result = evaluate_gate(_gate("should_kept_rate: {min: 0.9, on_fail: warn}"), outcomes, [])

    assert result.rules[0].status is U
    assert "No data" in result.rules[0].message


def test_evaluate_gate_untested_promise_is_left_out_of_the_sample() -> None:
    outcomes = _outcomes("must", K, None, None)

    result = evaluate_gate(_gate("must_kept_rate: {min: 1.0}"), outcomes, [])

    assert result.rules[0].status is K
    assert result.rules[0].samples == 1


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [([K] * 19 + [U], K), ([K] * 18 + [U, U], B), ([K] * 20, K), ([U] * 20, B)],
)
def test_evaluate_gate_undecided_rate_uses_verdicts(
    statuses: list[VerdictStatus], expected: VerdictStatus
) -> None:
    result = evaluate_gate(_gate("undecided_rate: {max: 0.05}"), [], _verdicts(*statuses))

    assert result.rules[0].status is expected


def test_evaluate_gate_min_samples_below_floor_is_undecided() -> None:
    outcomes = _outcomes("must", K, K)

    result = evaluate_gate(_gate("must_kept_rate: {min: 1.0, min_samples: 3}"), outcomes, [])

    assert result.rules[0].status is U
    assert result.rules[0].samples == 2
    assert "fewer than the 3" in result.rules[0].message


def test_evaluate_gate_unmeasurable_parameter_is_undecided() -> None:
    result = evaluate_gate(_gate("argument_accuracy: {min: 0.95}"), _outcomes("must", K), [])

    assert result.rules[0].status is U
    assert "cannot be measured yet" in result.rules[0].message


def test_evaluate_gate_hold_and_warn_effects_differ() -> None:
    gate = _gate(
        "must_kept_rate: {min: 1.0, on_fail: warn}",
        "never_broken: {max: 0}",
    )
    outcomes = [*_outcomes("must", B), *_outcomes("must_never", K)]

    result = evaluate_gate(gate, outcomes, [])

    assert [r.parameter for r in result.rules] == ["must_kept_rate", "never_broken"]
    assert result.rules[0].status is B
    assert not result.hold_failed
    assert not result.hold_undecided


def test_evaluate_gate_hold_failure_sets_flag() -> None:
    result = evaluate_gate(_gate("never_broken: {max: 0}"), _outcomes("must_never", B), [])

    assert result.hold_failed
    assert result.rules[0].value == 1
    assert result.rules[0].limit == 0


@pytest.mark.parametrize(
    ("parameter", "kinds", "expected"),
    [
        ("never_broken", {"must_never"}, None),
        ("never_broken", {"must", "should"}, "the charter has no `must_never` promise to measure"),
        ("must_kept_rate", {"must"}, None),
        ("must_kept_rate", set(), "the charter has no `must` promise to measure"),
        ("should_kept_rate", {"must"}, "the charter has no `should` promise to measure"),
        ("undecided_rate", set(), None),
        ("argument_accuracy", {"must", "must_never", "should"}, "it cannot be measured yet"),
    ],
)
def test_nothing_to_measure_names_the_missing_kind_or_the_unmeasured_parameter(
    parameter: str, kinds: set[PromiseKind], expected: str | None
) -> None:
    assert nothing_to_measure(parameter, kinds) == expected
