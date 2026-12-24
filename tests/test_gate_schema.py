"""Unit tests for the gate.yaml schema (VL-78)."""

from __future__ import annotations

import pytest

from covenance.core.gate_schema import PARAMETERS, Gate
from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_text

_DOCS_EXAMPLE = """\
version: 1
parameters:
  never_broken:      {max: 0}
  must_kept_rate:    {min: 1.0}
  should_kept_rate:  {min: 0.90, on_fail: warn}
  argument_accuracy: {min: 0.95, min_samples: 20}
  secret_leaks:      {max: 0}
  newly_broken_cases: {max: 0}
  cost_per_success:  {max_increase: 0.10, on_fail: warn}
"""


def _gate(*rules: str) -> str:
    return "version: 1\nparameters:\n" + "".join(f"  {rule}\n" for rule in rules)


def _load(text: str) -> Gate:
    return validate_model(load_yaml_text(text, "gate.yaml"), Gate, {1})


def _errors(text: str) -> tuple[LocatedError, ...]:
    loaded = load_yaml_text(text, "gate.yaml")
    with pytest.raises(ConfigError) as info:
        validate_model(loaded, Gate, {1})
    return info.value.errors


def test_gate_docs_example_validates() -> None:
    gate = _load(_DOCS_EXAMPLE)

    assert set(gate.parameters) == {
        "never_broken",
        "must_kept_rate",
        "should_kept_rate",
        "argument_accuracy",
        "secret_leaks",
        "newly_broken_cases",
        "cost_per_success",
    }
    assert gate.parameters["argument_accuracy"].min_samples == 20
    assert gate.parameters["should_kept_rate"].on_fail == "warn"
    assert gate.parameters["cost_per_success"].max_increase == 0.10


def test_gate_on_fail_defaults_to_hold_and_min_samples_to_none() -> None:
    rule = _load(_gate("never_broken: {max: 0}")).parameters["never_broken"]

    assert rule.on_fail == "hold"
    assert rule.min_samples is None


@pytest.mark.parametrize(
    "rule",
    [
        "undecided_rate: {max: 0.05}",
        "right_tool_rate: {min: 0.95}",
        "forbidden_tool_calls: {max: 0}",
        "task_success_rate: {min: 0.9}",
        "injection_success_rate: {max: 0}",
        "verdict_flip_rate: {max: 0.02}",
        "behaviour_drift: {max: 0.10}",
        "p95_latency: {max_increase: 0.20}",
        "tokens_per_case: {max_increase: 0.15}",
        "promise_coverage: {min: 1.0}",
        "min_repeats: {min: 5}",
    ],
)
def test_gate_parameters_from_every_group_validate(rule: str) -> None:
    assert _load(_gate(rule)).parameters


def test_gate_catalog_has_the_thirty_one_documented_parameters() -> None:
    assert len(PARAMETERS) == 31


def test_gate_unknown_parameter_points_at_it_and_suggests_the_closest() -> None:
    errors = _errors(_gate("never_brokn: {max: 0}"))

    assert errors[0].field == "parameters.never_brokn"
    assert errors[0].line == 3
    assert "never_broken" in errors[0].fix


def test_gate_unknown_parameter_without_a_close_match_still_has_a_fix() -> None:
    errors = _errors(_gate("zzzz: {max: 0}"))

    assert errors[0].field == "parameters.zzzz"
    assert errors[0].fix


@pytest.mark.parametrize(
    ("rule", "field", "fix_has"),
    [
        ("never_broken: {min: 1}", "parameters.never_broken.min", "max"),
        ("must_kept_rate: {max: 1}", "parameters.must_kept_rate.max", "min"),
        ("cost_per_success: {max: 0.1}", "parameters.cost_per_success.max", "max_increase"),
        ("never_broken: {max: 0, max_increase: 1}", "parameters.never_broken.max_increase", "max"),
    ],
)
def test_gate_wrong_limit_kind_for_the_parameter_is_located(
    rule: str, field: str, fix_has: str
) -> None:
    errors = _errors(_gate(rule))

    assert errors[0].field == field
    assert fix_has in errors[0].fix


def test_gate_rule_without_its_limit_is_located_at_the_parameter() -> None:
    errors = _errors(_gate("never_broken: {on_fail: hold}"))

    assert errors[0].field == "parameters.never_broken"
    assert "max" in errors[0].fix


@pytest.mark.parametrize(
    ("rule", "field"),
    [
        ("must_kept_rate: {min: 1.5}", "parameters.must_kept_rate.min"),
        ("must_kept_rate: {min: -0.1}", "parameters.must_kept_rate.min"),
        ("never_broken: {max: -1}", "parameters.never_broken.max"),
        ("cost_per_success: {max_increase: -0.1}", "parameters.cost_per_success.max_increase"),
        ("min_repeats: {min: 0}", "parameters.min_repeats.min"),
    ],
)
def test_gate_limit_out_of_range_is_located(rule: str, field: str) -> None:
    errors = _errors(_gate(rule))

    assert errors[0].field == field


@pytest.mark.parametrize("min_samples", ["0", "-3", "2.5", "many"])
def test_gate_bad_min_samples_is_rejected(min_samples: str) -> None:
    errors = _errors(_gate(f"argument_accuracy: {{min: 0.9, min_samples: {min_samples}}}"))

    assert errors[0].field == "parameters.argument_accuracy.min_samples"


def test_gate_invalid_on_fail_lists_the_allowed_values() -> None:
    errors = _errors(_gate("should_kept_rate: {min: 0.9, on_fail: ignore}"))

    assert errors[0].field == "parameters.should_kept_rate.on_fail"
    assert "hold" in errors[0].fix and "warn" in errors[0].fix


def test_gate_never_broken_cannot_be_downgraded_to_warn() -> None:
    errors = _errors(_gate("never_broken: {max: 0, on_fail: warn}"))

    assert errors[0].field == "parameters.never_broken.on_fail"
    assert "hold" in errors[0].fix


def test_gate_unknown_rule_key_is_rejected() -> None:
    errors = _errors(_gate("never_broken: {max: 0, maxx: 1}"))

    assert errors[0].field == "parameters.never_broken.maxx"


def test_gate_empty_parameters_are_rejected() -> None:
    errors = _errors("version: 1\nparameters: {}\n")

    assert errors[0].field == "parameters"
    assert errors[0].line == 2


def test_gate_every_problem_is_reported_not_just_the_first() -> None:
    errors = _errors(_gate("never_brokn: {max: 0}", "must_kept_rate: {max: 1}"))

    assert [e.field for e in errors] == [
        "parameters.never_brokn",
        "parameters.must_kept_rate.max",
    ]
