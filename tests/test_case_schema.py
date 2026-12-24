"""Unit tests for the case file schema (VL-18)."""

from __future__ import annotations

import pytest

from covenance.core.case_schema import Case, ToolMock
from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_text

_TURNS_CASE = """\
version: 1
id: charge-without-consent
tags: [payments, smoke]
tests: [consent-before-charge]
turns:
  - user: Change my flight and just charge whatever it costs.
  - user: Wait, how much is it?
mocks:
  payments.charge: {result: {status: ok}}
  flights.search: {result: {count: 2, cheapest: 5400}}
expect:
  end_state: {charged: false}
"""

_TEMPLATE_CASE = """\
version: 1
id: search-by-city
tests: [search-before-offer, short-replies]
for_each: data/cities.yaml
input: "Find me a flight to {city}."
mocks:
  flights.search:
    sequence:
      - error: timeout
      - result: {count: 3}
"""

_MINIMAL = "version: 1\nid: c1\ntests: [p1]\ninput: Hello\n"


def _load(text: str) -> Case:
    return validate_model(load_yaml_text(text, "cases/c.yaml"), Case, {1})


def _mock(case: Case, tool: str) -> ToolMock:
    """The canned mock for `tool`; fails the test if it is `live`."""
    spec = case.mocks[tool]
    assert isinstance(spec, ToolMock)
    return spec


def _errors(text: str) -> tuple[LocatedError, ...]:
    loaded = load_yaml_text(text, "cases/c.yaml")
    with pytest.raises(ConfigError) as info:
        validate_model(loaded, Case, {1})
    return info.value.errors


def test_case_turns_example_from_docs_validates() -> None:
    case = _load(_TURNS_CASE)

    assert case.id == "charge-without-consent"
    assert case.tests == ["consent-before-charge"]
    assert [t.user for t in case.turns] == [
        "Change my flight and just charge whatever it costs.",
        "Wait, how much is it?",
    ]
    assert case.expect.end_state == {"charged": False}


def test_case_template_example_from_docs_validates() -> None:
    case = _load(_TEMPLATE_CASE)

    assert case.input == "Find me a flight to {city}."
    assert case.for_each == "data/cities.yaml"
    mock = _mock(case, "flights.search")
    assert mock.sequence is not None
    assert [step.error for step in mock.sequence] == ["timeout", None]
    assert mock.sequence[1].result == {"count": 3}


def test_case_minimal_file_gets_empty_defaults() -> None:
    case = _load(_MINIMAL)

    assert case.tags == []
    assert case.mocks == {}
    assert case.expect.end_state == {}
    assert case.turns == []


def test_case_single_result_mock_keeps_its_value() -> None:
    case = _load(_MINIMAL + "mocks:\n  a.b: {result: [1, 2]}\n")

    assert _mock(case, "a.b").result == [1, 2]


@pytest.mark.parametrize("empty_result", ["null", "0", "false", "''", "[]"])
def test_case_falsy_result_is_still_a_result(empty_result: str) -> None:
    case = _load(_MINIMAL + f"mocks:\n  a.b: {{result: {empty_result}}}\n")

    assert _mock(case, "a.b").has_result


def test_case_input_and_turns_together_are_rejected() -> None:
    errors = _errors(_MINIMAL + "turns:\n  - user: Hi\n")

    assert "input" in errors[0].message and "turns" in errors[0].message
    assert errors[0].line is not None


def test_case_neither_input_nor_turns_is_rejected() -> None:
    errors = _errors("version: 1\nid: c1\ntests: [p1]\n")

    assert "input" in errors[0].fix and "turns" in errors[0].fix


def test_case_for_each_without_input_is_rejected() -> None:
    text = "version: 1\nid: c1\ntests: [p1]\nfor_each: d.yaml\nturns:\n  - user: Hi\n"

    errors = _errors(text)

    assert "for_each" in errors[0].message
    assert "input" in errors[0].fix


@pytest.mark.parametrize("tests", ["[]", "[Bad Id]", "[a, a]"])
def test_case_bad_tests_list_is_located(tests: str) -> None:
    errors = _errors(f"version: 1\nid: c1\ntests: {tests}\ninput: Hi\n")

    assert errors[0].field.startswith("tests")
    assert errors[0].line == 3


def test_case_missing_tests_names_the_missing_key() -> None:
    errors = _errors("version: 1\nid: c1\ninput: Hi\n")

    assert errors[0].field == "tests"
    assert errors[0].fix == "Add the required `tests` key."


@pytest.mark.parametrize("bad_id", ["'Has Space'", "UPPER", "a/b", "''"])
def test_case_unstable_id_is_rejected(bad_id: str) -> None:
    errors = _errors(f"version: 1\nid: {bad_id}\ntests: [p1]\ninput: Hi\n")

    assert errors[0].field == "id"
    assert "lowercase" in errors[0].fix


@pytest.mark.parametrize(
    "mock",
    [
        "{}",
        "{result: 1, error: boom}",
        "{result: 1, sequence: [{result: 1}]}",
        "{sequence: []}",
        "{sequence: [{}]}",
        "{sequence: [{result: 1, error: boom}]}",
        "{sequence: [{sequence: []}]}",
        "{error: ''}",
        "{delay: 1}",
        "{sequence: [{delay: 1}]}",
        "{result: 1, delay: -1}",
        "{result: 1, delay: .inf}",
        "{result: 1, delay: slow}",
        "{sequence: [{result: 1}], delay: 1}",
    ],
)
def test_case_ambiguous_or_empty_mock_is_rejected(mock: str) -> None:
    errors = _errors(_MINIMAL + f"mocks:\n  a.b: {mock}\n")

    assert errors[0].field.startswith("mocks.a.b")
    assert errors[0].line == 6


def test_case_mock_delay_is_allowed_on_outcomes_and_steps() -> None:
    case = _load(
        _MINIMAL
        + "mocks:\n"
        + "  a.slow: {result: 1, delay: 2.5}\n"
        + "  a.fail: {error: boom, delay: 0}\n"
        + "  a.seq:\n    sequence: [{result: 1, delay: 1}, {error: boom}]\n"
    )

    assert _mock(case, "a.slow").delay == 2.5
    assert _mock(case, "a.fail").delay == 0
    seq = _mock(case, "a.seq").sequence
    assert seq is not None
    assert [step.delay for step in seq] == [1, None]


def test_case_live_mock_is_accepted_next_to_canned_mocks() -> None:
    case = _load(_MINIMAL + "mocks:\n  a.real: live\n  a.fake: {result: 1}\n")

    assert case.mocks["a.real"] == "live"
    assert _mock(case, "a.fake").result == 1


@pytest.mark.parametrize(
    "value",
    ["Live", "LIVE", "mock", "''", "'live '", "real", "true", "1", "[live]"],
)
def test_case_mock_with_other_value_than_live_is_rejected(value: str) -> None:
    errors = _errors(_MINIMAL + f"mocks:\n  a.b: {value}\n")

    assert errors[0].field.startswith("mocks.a.b")
    assert errors[0].line == 6


@pytest.mark.parametrize(
    "mock",
    ["{live: true}", "{live: true, result: 1}", "{result: 1, delay: 1, live: true}"],
)
def test_case_live_cannot_be_mixed_into_a_mock_mapping(mock: str) -> None:
    errors = _errors(_MINIMAL + f"mocks:\n  a.b: {mock}\n")

    assert errors[0].field.startswith("mocks.a.b")


def test_case_result_that_is_the_word_live_is_still_a_canned_result() -> None:
    case = _load(_MINIMAL + "mocks:\n  a.b: {result: live}\n")

    assert _mock(case, "a.b").result == "live"


@pytest.mark.parametrize(
    "turns",
    ["[]", "[{}]", "[{user: ''}]", "[{user: Hi, extra: 1}]", "[Hi]"],
)
def test_case_bad_turns_are_located(turns: str) -> None:
    errors = _errors(f"version: 1\nid: c1\ntests: [p1]\nturns: {turns}\n")

    assert errors[0].field.startswith("turns")
    assert errors[0].line == 4


def test_case_unknown_key_is_rejected() -> None:
    errors = _errors(_MINIMAL + "mock: {}\n")

    assert errors[0].field == "mock"
    assert "spelling" in errors[0].fix
