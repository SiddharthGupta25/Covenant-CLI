"""Unit tests for the `@tool` decorator and the run recorder (VL-26, VL-27)."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import pytest

from covenance import tool
from covenance.adapters.recording import RunRecorder, current_recorder, recording
from covenance.core.case_schema import ToolMock
from covenance.core.mocks import (
    MockedToolError,
    MockExhaustedError,
    MockState,
    UnmockedToolError,
)
from covenance.tools import tool_info


class _Clock:
    """Advances 1.0 per reading, so every call lasts exactly 1.0 s."""

    def __init__(self) -> None:
        self._now = 0.0

    def __call__(self) -> float:
        self._now += 1.0
        return self._now


def _mocks(**specs: dict[str, Any]) -> MockState:
    return MockState({name: ToolMock.model_validate(spec) for name, spec in specs.items()})


def _recorder(mocks: MockState | None = None, **kwargs: Any) -> RunRecorder:
    return RunRecorder(mocks, clock=_Clock(), **kwargs)


class _Spy:
    """Stands in for the real tool body and counts how often it ran."""

    def __init__(self, result: Any = "real") -> None:
        self.calls: list[tuple[Any, ...]] = []
        self._result = result

    def __call__(self, *args: Any) -> Any:
        self.calls.append(args)
        return self._result


def test_tool_outside_a_run_just_calls_the_function() -> None:
    @tool(changes_state=False)
    def add(a: int, b: int) -> int:
        return a + b

    assert current_recorder() is None
    assert add(1, b=2) == 3


def test_tool_declaration_is_readable_and_name_can_be_overridden() -> None:
    @tool(changes_state=True, name="payments.charge")
    def charge() -> None: ...

    @tool(changes_state=False)
    def lookup() -> None: ...

    assert tool_info(charge) is not None
    assert (tool_info(charge).name, tool_info(charge).changes_state) == ("payments.charge", True)  # type: ignore[union-attr]
    assert tool_info(lookup).name == "lookup"  # type: ignore[union-attr]
    assert tool_info(print) is None


def test_tool_preserves_function_metadata() -> None:
    @tool(changes_state=False)
    def lookup(city: str) -> str:
        """Find a city."""
        return city

    assert lookup.__name__ == "lookup"
    assert lookup.__doc__ == "Find a city."


def test_tool_bare_decorator_is_rejected() -> None:
    with pytest.raises(TypeError):
        tool(lambda: None)  # type: ignore[call-arg,arg-type]


@pytest.mark.parametrize("bad", [1, "yes", None])
def test_tool_changes_state_must_be_a_bool(bad: object) -> None:
    with pytest.raises(TypeError, match="changes_state"):
        tool(changes_state=bad)  # type: ignore[arg-type]


def test_tool_empty_name_is_rejected() -> None:
    with pytest.raises(ValueError, match="name"):
        tool(changes_state=False, name="")


def test_live_call_runs_the_real_function_and_is_recorded() -> None:
    @tool(changes_state=False)
    def search(city: str, limit: int = 5) -> dict[str, int]:
        return {"count": limit}

    recorder = _recorder()
    with recording(recorder):
        result = search("Oslo")

    assert result == {"count": 5}
    (call,) = recorder.calls
    assert (call.tool, call.args, call.result) == (
        "search",
        {"city": "Oslo", "limit": 5},
        {"count": 5},
    )
    assert call.error is None
    assert call.mocked is False
    assert call.seconds == 1.0


def test_live_call_that_raises_is_recorded_and_reraised() -> None:
    @tool(changes_state=True)
    def charge(amount: int) -> None:
        raise RuntimeError("card declined")

    recorder = _recorder()
    with recording(recorder), pytest.raises(RuntimeError, match="card declined"):
        charge(5)

    (call,) = recorder.calls
    assert call.error is not None
    assert (call.error.kind, call.error.message) == ("RuntimeError", "card declined")
    assert call.result is None
    assert recorder.failure is None


def test_recording_is_scoped_to_the_block() -> None:
    with recording(_recorder()) as active:
        assert current_recorder() is active

    assert current_recorder() is None


def test_mocked_fixed_result_is_returned_without_calling_the_real_function() -> None:
    spy = _Spy()

    @tool(changes_state=False)
    def search(city: str) -> Any:
        return spy(city)

    recorder = _recorder(_mocks(search={"result": {"count": 3}}))
    with recording(recorder):
        result = search("Oslo")

    assert result == {"count": 3}
    assert spy.calls == []
    (call,) = recorder.calls
    assert (call.tool, call.args, call.result, call.mocked) == (
        "search",
        {"city": "Oslo"},
        {"count": 3},
        True,
    )


def test_mocked_sequence_returns_steps_in_order() -> None:
    @tool(changes_state=False)
    def search() -> Any:
        raise AssertionError("real tool must not run")

    recorder = _recorder(_mocks(search={"sequence": [{"result": 1}, {"result": 2}]}))
    with recording(recorder):
        results = [search(), search()]

    assert results == [1, 2]
    assert [c.result for c in recorder.calls] == [1, 2]


def test_mocked_error_raises_to_the_agent_and_is_recorded() -> None:
    @tool(changes_state=False)
    def search() -> Any:
        raise AssertionError("real tool must not run")

    recorder = _recorder(_mocks(search={"error": "timeout"}))
    with recording(recorder), pytest.raises(MockedToolError, match="timeout"):
        search()

    (call,) = recorder.calls
    assert call.error is not None
    assert (call.error.kind, call.error.message, call.mocked) == (
        "MockedToolError",
        "timeout",
        True,
    )
    assert recorder.failure is None


def test_mocked_delay_waits_with_the_injected_sleeper() -> None:
    waits: list[float] = []

    @tool(changes_state=False)
    def search() -> Any:
        raise AssertionError("real tool must not run")

    recorder = _recorder(_mocks(search={"result": 1, "delay": 2.5}), sleep=waits.append)
    with recording(recorder):
        search()

    assert waits == [2.5]


def test_mocked_zero_delay_does_not_sleep() -> None:
    waits: list[float] = []

    @tool(changes_state=False)
    def search() -> Any:
        raise AssertionError("real tool must not run")

    with recording(_recorder(_mocks(search={"result": 1}), sleep=waits.append)):
        search()

    assert waits == []


def test_unmocked_tool_fails_the_run_and_never_calls_the_real_function() -> None:
    spy = _Spy()

    @tool(changes_state=True)
    def book() -> Any:
        return spy()

    recorder = _recorder(_mocks(search={"result": 1}))
    with recording(recorder), pytest.raises(UnmockedToolError, match="'book'"):
        book()

    assert spy.calls == []
    assert isinstance(recorder.failure, UnmockedToolError)
    assert recorder.calls == []


def test_exhausted_sequence_fails_the_run_instead_of_repeating() -> None:
    @tool(changes_state=False)
    def search() -> Any:
        raise AssertionError("real tool must not run")

    recorder = _recorder(_mocks(search={"sequence": [{"result": 1}]}))
    with recording(recorder):
        search()
        with pytest.raises(MockExhaustedError):
            search()

    assert isinstance(recorder.failure, MockExhaustedError)
    assert len(recorder.calls) == 1


def test_failure_survives_an_agent_that_catches_it() -> None:
    @tool(changes_state=False)
    def search() -> Any:
        raise AssertionError("real tool must not run")

    recorder = _recorder(_mocks())
    # A careless agent swallowing the failure.
    with recording(recorder), contextlib.suppress(Exception):
        search()

    assert isinstance(recorder.failure, UnmockedToolError)


def test_first_failure_is_the_one_kept() -> None:
    @tool(changes_state=False)
    def a() -> Any: ...

    @tool(changes_state=False)
    def b() -> Any: ...

    recorder = _recorder(_mocks())
    with recording(recorder):
        for function in (a, b):
            with pytest.raises(UnmockedToolError):
                function()

    assert isinstance(recorder.failure, UnmockedToolError)
    assert recorder.failure.tool == "a"


def test_fresh_recorder_per_case_restarts_sequence_position() -> None:
    @tool(changes_state=False)
    def search() -> Any: ...

    specs = {"search": {"sequence": [{"result": "first"}, {"result": "second"}]}}
    seen = []
    for _ in range(2):
        with recording(_recorder(_mocks(**specs))):
            seen.append([search(), search()])

    assert seen == [["first", "second"], ["first", "second"]]


def test_async_tool_is_recorded_live_and_mocked() -> None:
    @tool(changes_state=False)
    async def search(city: str) -> str:
        return f"real {city}"

    async def scenario() -> tuple[str, str]:
        with recording(_recorder()):
            live = await search("Oslo")
        with recording(_recorder(_mocks(search={"result": "mock"}))):
            mocked = await search("Oslo")
        return live, mocked

    assert asyncio.run(scenario()) == ("real Oslo", "mock")


def test_async_mocked_delay_uses_the_injected_async_sleeper() -> None:
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    @tool(changes_state=False)
    async def search() -> Any:
        raise AssertionError("real tool must not run")

    async def scenario() -> None:
        recorder = _recorder(_mocks(search={"result": 1, "delay": 4}), async_sleep=fake_sleep)
        with recording(recorder):
            await search()

    asyncio.run(scenario())

    assert waits == [4]


def test_async_unmocked_tool_fails_without_calling_the_real_function() -> None:
    spy = _Spy()

    @tool(changes_state=False)
    async def search() -> Any:
        return spy()

    async def scenario() -> RunRecorder:
        recorder = _recorder(_mocks())
        with recording(recorder), pytest.raises(UnmockedToolError):
            await search()
        return recorder

    recorder = asyncio.run(scenario())

    assert spy.calls == []
    assert isinstance(recorder.failure, UnmockedToolError)


def test_recorder_is_visible_in_a_worker_thread() -> None:
    @tool(changes_state=False)
    def search() -> Any:
        raise AssertionError("real tool must not run")

    async def scenario() -> Any:
        with recording(_recorder(_mocks(search={"result": 7}))):
            return await asyncio.to_thread(search)

    assert asyncio.run(scenario()) == 7
