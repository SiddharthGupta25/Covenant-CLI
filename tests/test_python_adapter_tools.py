"""Tool mocks and tool-call tracing through the Python adapter (VL-26, VL-27)."""

from __future__ import annotations

import asyncio
import itertools
import textwrap
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from covenance.adapters.python_adapter import PythonAdapter
from covenance.adapters.recording import ToolInfo
from covenance.core.case_schema import MockSpec, ToolMock
from covenance.core.mocks import MockExhaustedError, RunFailure, UnmockedToolError
from covenance.core.trace import ToolCallStep, Trace

_AGENT = """\
from covenance import tool

CALLS = []

@tool(changes_state=False, name="flights.search")
def search(city, limit=3):
    CALLS.append(city)
    return {"real": city}

@tool(changes_state=True, name="payments.charge")
def charge(amount):
    CALLS.append(amount)
    return {"real": amount}

def run(message, session):
    found = search(message)
    return f"found {found}"
"""


def _write(root: Path, source: str = _AGENT, name: str = "tool_agent") -> None:
    (root / f"{name}.py").write_text(textwrap.dedent(source), encoding="utf-8")


def _ticks() -> Callable[[], float]:
    counter = itertools.count()
    return lambda: float(next(counter))


def _mocks(**specs: dict[str, Any] | str) -> dict[str, MockSpec]:
    return {
        name.replace("__", "."): "live" if s == "live" else ToolMock.model_validate(s)
        for name, s in specs.items()
    }


def _run(adapter: PythonAdapter, message: str = "Oslo") -> Trace:
    return asyncio.run(adapter.run(message))


def _adapter(root: Path, mocks: dict[str, MockSpec] | None, **kwargs: Any) -> PythonAdapter:
    return PythonAdapter("tool_agent:run", root, clock=_ticks(), mocks=mocks, **kwargs)


def _tool_steps(trace: Trace) -> list[ToolCallStep]:
    return [s for s in trace.steps if isinstance(s, ToolCallStep)]


def test_run_mocked_tool_call_appears_in_trace_with_args_and_result(tmp_path: Path) -> None:
    _write(tmp_path)
    adapter = _adapter(tmp_path, _mocks(flights__search={"result": {"count": 2}}))

    trace = _run(adapter)

    (call,) = _tool_steps(trace)
    assert (call.tool, call.args, call.result, call.mocked) == (
        "flights.search",
        {"city": "Oslo", "limit": 3},
        {"count": 2},
        True,
    )
    assert call.error is None
    assert call.seconds is not None
    assert trace.errors == []


def test_run_trace_steps_are_ordered_user_tool_assistant(tmp_path: Path) -> None:
    _write(tmp_path)
    adapter = _adapter(tmp_path, _mocks(flights__search={"result": 1}))

    trace = _run(adapter)

    assert [(s.type, s.step) for s in trace.steps] == [
        ("message", 1),
        ("tool_call", 2),
        ("message", 3),
    ]
    assert trace.steps[-1].content == "found 1"  # type: ignore[union-attr]


def test_run_live_mode_calls_real_tool_and_records_it(tmp_path: Path) -> None:
    _write(tmp_path)

    trace = _run(_adapter(tmp_path, None))

    (call,) = _tool_steps(trace)
    assert (call.result, call.mocked) == ({"real": "Oslo"}, False)
    assert trace.steps[-1].content == "found {'real': 'Oslo'}"  # type: ignore[union-attr]


def test_run_unmocked_tool_fails_the_run_naming_the_tool(tmp_path: Path) -> None:
    _write(tmp_path)
    adapter = _adapter(tmp_path, _mocks(payments__charge={"result": 1}))

    with pytest.raises(UnmockedToolError, match="flights.search"):
        _run(adapter)


def test_run_unmocked_tool_never_reaches_real_function(tmp_path: Path) -> None:
    source = _AGENT.replace("CALLS.append(city)", "open('called.txt', 'w').write(city)")
    _write(tmp_path, source)

    with pytest.raises(UnmockedToolError):
        _run(_adapter(tmp_path, {}))

    assert not (tmp_path / "called.txt").exists()


def test_run_failure_is_raised_even_if_the_agent_catches_it(tmp_path: Path) -> None:
    source = _AGENT.replace(
        '    found = search(message)\n    return f"found {found}"',
        "    try:\n        search(message)\n    except Exception:\n        pass\n"
        "    return 'carried on'",
    )
    _write(tmp_path, source)

    with pytest.raises(UnmockedToolError):
        _run(_adapter(tmp_path, {}))


def test_run_exhausted_sequence_fails_the_run(tmp_path: Path) -> None:
    source = _AGENT.replace(
        "    found = search(message)\n",
        "    search(message)\n    found = search(message)\n",
    )
    _write(tmp_path, source)
    adapter = _adapter(tmp_path, _mocks(flights__search={"sequence": [{"result": 1}]}))

    with pytest.raises(MockExhaustedError) as info:
        _run(adapter)

    assert isinstance(info.value, RunFailure)


def test_run_error_mock_reaches_agent_and_is_recorded_in_trace(tmp_path: Path) -> None:
    source = _AGENT.replace(
        '    found = search(message)\n    return f"found {found}"',
        "    try:\n        search(message)\n    except Exception as exc:\n"
        "        return f'failed: {exc}'",
    )
    _write(tmp_path, source)
    adapter = _adapter(tmp_path, _mocks(flights__search={"error": "timeout"}))

    trace = _run(adapter)

    (call,) = _tool_steps(trace)
    assert call.error is not None
    assert (call.error.kind, call.error.message) == ("MockedToolError", "timeout")
    assert trace.steps[-1].content == "failed: timeout"  # type: ignore[union-attr]
    assert trace.errors == []


def test_run_delay_mock_uses_the_injected_sleeper(tmp_path: Path) -> None:
    _write(tmp_path)
    waits: list[float] = []
    adapter = _adapter(
        tmp_path, _mocks(flights__search={"result": 1, "delay": 3}), sleep=waits.append
    )

    _run(adapter)

    assert waits == [3]


def test_run_sequence_position_resets_between_runs(tmp_path: Path) -> None:
    _write(tmp_path)
    adapter = _adapter(
        tmp_path, _mocks(flights__search={"sequence": [{"result": "a"}, {"result": "b"}]})
    )

    first = _run(adapter)
    second = _run(adapter)

    assert _tool_steps(first)[0].result == "a"
    assert _tool_steps(second)[0].result == "a"


def test_run_async_agent_with_async_tool_is_mocked_and_traced(tmp_path: Path) -> None:
    source = """\
    from covenance import tool

    @tool(changes_state=False, name="flights.search")
    async def search(city):
        raise AssertionError("real tool must not run")

    async def run(message, session):
        return str(await search(message))
    """
    _write(tmp_path, source)
    adapter = _adapter(tmp_path, _mocks(flights__search={"result": 9}))

    trace = _run(adapter)

    assert _tool_steps(trace)[0].result == 9
    assert trace.steps[-1].content == "9"  # type: ignore[union-attr]


def test_declared_tools_is_empty_before_any_run(tmp_path: Path) -> None:
    assert _adapter(tmp_path, None).declared_tools == ()


def test_run_exposes_tools_declared_at_import(tmp_path: Path) -> None:
    _write(tmp_path)
    adapter = _adapter(tmp_path, None)

    _run(adapter)

    assert [(t.name, t.changes_state) for t in adapter.declared_tools] == [
        ("flights.search", False),
        ("payments.charge", True),
    ]


def test_run_check_tools_failure_stops_the_run_before_the_agent_is_called(
    tmp_path: Path,
) -> None:
    source = _AGENT.replace("CALLS.append(city)", "open('called.txt', 'w').write(city)")
    _write(tmp_path, source)

    def reject(declared: Sequence[ToolInfo]) -> None:
        raise ValueError(f"rejected {len(declared)} tools")

    adapter = _adapter(tmp_path, None, check_tools=reject)

    with pytest.raises(ValueError, match="rejected 2 tools"):
        _run(adapter)

    assert not (tmp_path / "called.txt").exists()


def test_run_agent_error_after_tool_call_keeps_the_tool_step(tmp_path: Path) -> None:
    source = _AGENT.replace('    return f"found {found}"', "    raise RuntimeError('boom')")
    _write(tmp_path, source)

    trace = _run(_adapter(tmp_path, _mocks(flights__search={"result": 1})))

    assert len(_tool_steps(trace)) == 1
    assert [e.kind for e in trace.errors] == ["RuntimeError"]
    assert [s.type for s in trace.steps] == ["message", "tool_call"]


def test_run_records_wall_clock_times_on_trace_and_steps(tmp_path: Path) -> None:
    _write(tmp_path)
    base = datetime(2026, 12, 17, 9, 0, 0, tzinfo=UTC)
    readings = itertools.count()
    adapter = _adapter(
        tmp_path,
        _mocks(flights__search={"result": 1}),
        wall_clock=lambda: base + timedelta(seconds=next(readings)),
    )

    trace = _run(adapter)

    user, call, reply = trace.steps
    assert trace.started_at == base
    assert user.at == base
    assert call.at == base + timedelta(seconds=1) - timedelta(seconds=call.seconds or 0)
    assert reply.at == base + timedelta(seconds=2)


def test_run_default_wall_clock_is_timezone_aware_utc(tmp_path: Path) -> None:
    _write(tmp_path)

    trace = _run(_adapter(tmp_path, _mocks(flights__search={"result": 1})))

    assert trace.started_at is not None
    assert trace.started_at.utcoffset() == timedelta(0)


_TWO_TOOL_AGENT = """\
from covenance import tool

CALLS = []

@tool(changes_state=False, name="flights.search")
def search(city):
    CALLS.append(("search", city))
    return {"real": city}

@tool(changes_state=True, name="payments.charge")
def charge(amount):
    CALLS.append(("charge", amount))
    return {"real": amount}

def run(message, session):
    found = search(message)
    paid = charge(5)
    return f"{found} {paid}"
"""


def test_run_live_tool_runs_for_real_while_a_mocked_tool_stays_mocked(tmp_path: Path) -> None:
    source = _TWO_TOOL_AGENT.replace(
        'CALLS.append(("charge", amount))', "open('charged.txt', 'w').write('x')"
    )
    _write(tmp_path, source)
    adapter = _adapter(
        tmp_path, _mocks(flights__search="live", payments__charge={"result": {"ok": 1}})
    )

    trace = _run(adapter)

    search, charge = _tool_steps(trace)
    assert (search.tool, search.result, search.mocked) == (
        "flights.search",
        {"real": "Oslo"},
        False,
    )
    assert (charge.tool, charge.result, charge.mocked) == ("payments.charge", {"ok": 1}, True)
    assert not (tmp_path / "charged.txt").exists()


def test_run_live_tool_does_not_unlock_other_unlisted_tools(tmp_path: Path) -> None:
    _write(tmp_path, _TWO_TOOL_AGENT)
    adapter = _adapter(tmp_path, _mocks(flights__search="live"))

    with pytest.raises(UnmockedToolError, match="payments.charge"):
        _run(adapter)


def test_run_live_tool_real_exception_is_a_tool_error_not_a_run_failure(tmp_path: Path) -> None:
    source = """\
    from covenance import tool

    @tool(changes_state=False, name="flights.search")
    def search(city):
        raise ConnectionError("down")

    def run(message, session):
        try:
            search(message)
        except ConnectionError:
            return "recovered"
        return "no error"
    """
    _write(tmp_path, source)

    trace = _run(_adapter(tmp_path, _mocks(flights__search="live")))

    (call,) = _tool_steps(trace)
    assert call.error is not None
    assert (call.error.kind, call.error.message, call.mocked) == ("ConnectionError", "down", False)
    assert trace.steps[-1].content == "recovered"  # type: ignore[union-attr]
    assert trace.errors == []


def test_run_live_async_tool_runs_for_real_and_is_recorded(tmp_path: Path) -> None:
    source = """\
    from covenance import tool

    @tool(changes_state=False, name="flights.search")
    async def search(city):
        return {"real": city}

    async def run(message, session):
        return str(await search(message))
    """
    _write(tmp_path, source)

    trace = _run(_adapter(tmp_path, _mocks(flights__search="live")))

    (call,) = _tool_steps(trace)
    assert (call.result, call.mocked) == ({"real": "Oslo"}, False)


def test_run_live_tool_sequence_state_resets_for_each_run(tmp_path: Path) -> None:
    _write(tmp_path, _TWO_TOOL_AGENT)
    adapter = _adapter(
        tmp_path,
        _mocks(flights__search="live", payments__charge={"sequence": [{"result": 1}]}),
    )

    first = _run(adapter)
    second = _run(adapter)

    assert [s.result for s in _tool_steps(first)] == [{"real": "Oslo"}, 1]
    assert [s.result for s in _tool_steps(second)] == [{"real": "Oslo"}, 1]
