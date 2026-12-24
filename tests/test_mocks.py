"""Unit tests for the tool mock engine (VL-26, VL-27)."""

from __future__ import annotations

import pytest

from covenance.core.case_schema import MockSpec, ToolMock
from covenance.core.exit_codes import ExitCode, VowError
from covenance.core.mocks import (
    MockExhaustedError,
    MockOutcome,
    MockState,
    RunFailure,
    UnmockedToolError,
)


def _state(**mocks: dict[str, object]) -> MockState:
    return MockState({name: ToolMock.model_validate(spec) for name, spec in mocks.items()})


def test_next_outcome_fixed_mock_returns_same_result_every_call() -> None:
    state = _state(search={"result": {"count": 2}})

    first = state.next_outcome("search")
    second = state.next_outcome("search")

    assert first == second == MockOutcome(result={"count": 2})


def test_next_outcome_fixed_result_null_is_a_valid_result() -> None:
    state = _state(search={"result": None})

    assert state.next_outcome("search") == MockOutcome(result=None, error=None)


def test_next_outcome_error_mock_returns_error_every_call() -> None:
    state = _state(search={"error": "timeout"})

    assert state.next_outcome("search").error == "timeout"
    assert state.next_outcome("search").error == "timeout"


@pytest.mark.parametrize("delay", [0, 0.5, 30])
def test_next_outcome_delay_is_reported_for_the_caller_to_wait(delay: float) -> None:
    state = _state(search={"result": 1, "delay": delay})

    assert state.next_outcome("search").delay == delay


def test_next_outcome_no_delay_means_zero() -> None:
    assert _state(search={"result": 1}).next_outcome("search").delay == 0.0


def test_next_outcome_sequence_returns_steps_in_order() -> None:
    state = _state(
        search={"sequence": [{"error": "timeout"}, {"result": 1, "delay": 2}, {"result": 2}]}
    )

    outcomes = [state.next_outcome("search") for _ in range(3)]

    assert outcomes == [
        MockOutcome(error="timeout"),
        MockOutcome(result=1, delay=2),
        MockOutcome(result=2),
    ]


def test_next_outcome_exhausted_sequence_fails_instead_of_repeating() -> None:
    state = _state(search={"sequence": [{"result": 1}, {"result": 2}]})
    state.next_outcome("search")
    state.next_outcome("search")

    with pytest.raises(MockExhaustedError, match=r"'search'.*2 step") as info:
        state.next_outcome("search")

    assert info.value.tool == "search"
    assert info.value.steps == 2


def test_next_outcome_exhausted_sequence_keeps_failing() -> None:
    state = _state(search={"sequence": [{"result": 1}]})
    state.next_outcome("search")

    for _ in range(2):
        with pytest.raises(MockExhaustedError):
            state.next_outcome("search")


def test_next_outcome_unmocked_tool_raises_with_a_fix() -> None:
    state = _state(search={"result": 1})

    with pytest.raises(UnmockedToolError, match=r"'book'.*mocks: book:") as info:
        state.next_outcome("book")

    assert info.value.tool == "book"


def test_next_outcome_empty_mock_set_rejects_every_tool() -> None:
    with pytest.raises(UnmockedToolError):
        MockState({}).next_outcome("anything")


def test_run_failures_share_one_base_type() -> None:
    assert issubclass(UnmockedToolError, RunFailure)
    assert issubclass(MockExhaustedError, RunFailure)


@pytest.mark.parametrize(
    "failure",
    [UnmockedToolError("book"), MockExhaustedError("search", 2)],
    ids=["unmocked", "exhausted"],
)
def test_run_failures_map_to_exit_code_4(failure: RunFailure) -> None:
    assert isinstance(failure, VowError)
    assert failure.exit_code == ExitCode.ENVIRONMENT_FAILURE
    assert int(failure.exit_code) == 4


def test_next_outcome_sequence_position_is_per_tool() -> None:
    state = _state(a={"sequence": [{"result": "a1"}, {"result": "a2"}]}, b={"result": "b"})

    state.next_outcome("a")
    state.next_outcome("b")

    assert state.next_outcome("a").result == "a2"


def test_mock_state_fresh_instance_restarts_sequence() -> None:
    mocks = {"search": ToolMock.model_validate({"sequence": [{"result": 1}, {"result": 2}]})}
    first_case = MockState(mocks)
    first_case.next_outcome("search")
    first_case.next_outcome("search")

    second_case = MockState(mocks)

    assert second_case.next_outcome("search").result == 1


def test_next_outcome_result_edits_do_not_leak_into_later_calls() -> None:
    state = _state(search={"result": {"items": [1]}})
    state.next_outcome("search").result["items"].append(2)

    assert state.next_outcome("search").result == {"items": [1]}


def _live_state(**mocks: dict[str, object] | str) -> MockState:
    specs: dict[str, MockSpec] = {}
    for name, spec in mocks.items():
        specs[name] = "live" if spec == "live" else ToolMock.model_validate(spec)
    return MockState(specs)


def test_next_outcome_live_tool_returns_call_through() -> None:
    state = _live_state(search="live")

    outcome = state.next_outcome("search")

    assert outcome == MockOutcome.call_through()
    assert outcome.live
    assert outcome.error is None
    assert outcome.delay == 0.0


def test_next_outcome_canned_outcomes_are_never_live() -> None:
    state = _live_state(a={"result": 1}, b={"error": "boom"}, c={"sequence": [{"result": 1}]})

    assert not any(state.next_outcome(name).live for name in ("a", "b", "c"))


def test_next_outcome_live_tool_answers_every_call_without_running_out() -> None:
    state = _live_state(search="live")

    outcomes = [state.next_outcome("search") for _ in range(5)]

    assert all(outcome.live for outcome in outcomes)


def test_next_outcome_unlisted_tool_still_fails_next_to_a_live_one() -> None:
    state = _live_state(search="live", lookup={"result": 1})

    with pytest.raises(UnmockedToolError, match="'book'"):
        state.next_outcome("book")


def test_next_outcome_live_calls_do_not_move_another_tools_sequence() -> None:
    state = _live_state(search="live", lookup={"sequence": [{"result": 1}, {"result": 2}]})

    state.next_outcome("search")
    first = state.next_outcome("lookup")
    state.next_outcome("search")
    second = state.next_outcome("lookup")

    assert (first.result, second.result) == (1, 2)
