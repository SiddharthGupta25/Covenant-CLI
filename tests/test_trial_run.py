"""Tests for running one case, including shared mock state across turns (#28)."""

from __future__ import annotations

import asyncio
import textwrap
from pathlib import Path

import pytest

from covenance.adapters.base import AdapterError
from covenance.core.exit_codes import ExitCode
from covenance.core.mocks import MockExhaustedError, UnmockedToolError
from covenance.core.trace import MessageStep, ToolCallStep, Trace
from covenance.services import trial_run
from covenance.services.trial_expand import CaseRun, expand_case
from covenance.services.trial_run import case_mocks, run_case, run_cases
from covenance.services.trial_select import load_cases
from covenance.services.trial_store import load_trace, save_trace

_AGENT = """\
from covenance import tool

@tool(changes_state=False, name="flights.search")
def search(city):
    return {"real": city}

def run(message, session):
    if message == "boom":
        raise RuntimeError("boom")
    session["n"] = session.get("n", 0) + 1
    try:
        found = search(message)
    except Exception as exc:
        found = f"failed:{exc}"
    return f"turn {session['n']}: {found}"
"""

_SEQUENCE = """\
mocks:
  flights.search:
    sequence:
      - error: timeout
      - result: {count: 3}
"""


def _runs(root: Path, case_id: str, body: str) -> list[CaseRun]:
    (root / "agent.py").write_text(textwrap.dedent(_AGENT), encoding="utf-8")
    cases = root / "cases"
    cases.mkdir(exist_ok=True)
    (cases / f"{case_id}.yaml").write_text(
        f"version: 1\nid: {case_id}\ntests: [p]\n{body}", encoding="utf-8"
    )
    return [r for c in load_cases(root) if c.model.id == case_id for r in expand_case(c, root)]


def _run(run: CaseRun, root: Path) -> Trace:
    return asyncio.run(run_case(run, "agent:run", root))


def _replies(trace: Trace) -> list[str]:
    return [s.content for s in trace.steps if isinstance(s, MessageStep) and s.role == "assistant"]


def test_case_mocks_distinguishes_missing_key_from_empty(tmp_path: Path) -> None:
    live = _runs(tmp_path, "live", "input: hi\n")[0]
    empty = _runs(tmp_path, "empty", "input: hi\nmocks: {}\n")[0]

    assert case_mocks(live) is None
    assert case_mocks(empty) == {}


def test_run_case_without_mocks_runs_real_tools(tmp_path: Path) -> None:
    run = _runs(tmp_path, "live", "input: Pune\n")[0]

    trace = _run(run, tmp_path)

    calls = [s for s in trace.steps if isinstance(s, ToolCallStep)]
    assert [c.mocked for c in calls] == [False]
    assert _replies(trace) == ["turn 1: {'real': 'Pune'}"]


def test_run_case_multi_turn_shares_mock_sequence_and_session(tmp_path: Path) -> None:
    run = _runs(tmp_path, "multi", "turns:\n  - user: a\n  - user: b\n" + _SEQUENCE)[0]

    trace = _run(run, tmp_path)

    assert _replies(trace) == ["turn 1: failed:timeout", "turn 2: {'count': 3}"]
    assert [s.step for s in trace.steps] == list(range(1, len(trace.steps) + 1))


def test_run_case_each_case_starts_its_sequence_from_the_top(tmp_path: Path) -> None:
    first = _runs(tmp_path, "one", "input: a\n" + _SEQUENCE)[0]
    second = _runs(tmp_path, "two", "input: a\n" + _SEQUENCE)[0]

    assert _replies(_run(first, tmp_path)) == ["turn 1: failed:timeout"]
    assert _replies(_run(second, tmp_path)) == ["turn 1: failed:timeout"]


def test_run_case_agent_error_is_recorded_and_later_turns_still_run(tmp_path: Path) -> None:
    body = "turns:\n  - user: boom\n  - user: later\nmocks:\n  flights.search: {result: ok}\n"
    run = _runs(tmp_path, "err", body)[0]

    trace = _run(run, tmp_path)

    assert [(e.kind, e.message, e.turn) for e in trace.errors] == [("RuntimeError", "boom", 1)]
    assert _replies(trace) == ["turn 1: ok"]
    assert [s.content for s in trace.steps if isinstance(s, MessageStep)][:2] == ["boom", "later"]


def test_run_case_unmocked_tool_raises_run_failure(tmp_path: Path) -> None:
    run = _runs(tmp_path, "bare", "input: a\nmocks: {}\n")[0]

    with pytest.raises(UnmockedToolError):
        _run(run, tmp_path)


def test_run_case_bad_target_raises_adapter_error(tmp_path: Path) -> None:
    run = _runs(tmp_path, "x", "input: a\n")[0]

    with pytest.raises(AdapterError):
        asyncio.run(run_case(run, "nope:run", tmp_path))


def _two_runs(root: Path, first_body: str, second_body: str) -> list[CaseRun]:
    return _runs(root, "a-first", first_body) + _runs(root, "b-second", second_body)


def test_run_cases_failed_case_is_recorded_and_the_rest_still_run(tmp_path: Path) -> None:
    runs = _two_runs(
        tmp_path, "input: a\nmocks: {}\n", "input: b\nmocks: {flights.search: {result: ok}}\n"
    )

    report = asyncio.run(run_cases(runs, "agent:run", tmp_path))

    first, second = report.results
    assert first.failure is not None and "no mock for it" in first.failure
    assert [e.kind for e in first.trace.errors] == ["UnmockedToolError"]
    assert first.trace.errors[0].message == first.failure
    assert second.failure is None and second.trace.errors == []
    assert report.aborted is None
    assert report.exit_code is ExitCode.ENVIRONMENT_FAILURE


def test_run_cases_adapter_error_stops_the_run_and_leaves_cases_unrun(tmp_path: Path) -> None:
    runs = _two_runs(tmp_path, "input: a\n", "input: b\n")

    report = asyncio.run(run_cases(runs, "nope:run", tmp_path))

    assert report.results == ()
    assert report.aborted is not None and "nope" in report.aborted
    assert report.exit_code is ExitCode.ENVIRONMENT_FAILURE


def test_run_cases_all_ok_exits_zero(tmp_path: Path) -> None:
    runs = _runs(tmp_path, "fine", "input: a\n")

    report = asyncio.run(run_cases(runs, "agent:run", tmp_path))

    assert [r.failure for r in report.results] == [None]
    assert report.exit_code is ExitCode.OK


def test_run_cases_agent_exception_is_not_an_infrastructure_failure(tmp_path: Path) -> None:
    runs = _runs(tmp_path, "err", "input: boom\nmocks: {}\n")

    report = asyncio.run(run_cases(runs, "agent:run", tmp_path))

    assert report.results[0].failure is None
    assert report.exit_code is ExitCode.OK


def test_run_case_failure_on_later_turn_carries_the_whole_conversation(tmp_path: Path) -> None:
    body = (
        "turns:\n  - user: a\n  - user: b\n"
        "mocks:\n  flights.search:\n    sequence:\n      - result: 1\n"
    )
    run = _runs(tmp_path, "late", body)[0]

    with pytest.raises(MockExhaustedError) as caught:
        _run(run, tmp_path)

    trace = caught.value.trace
    assert trace is not None
    contents = [s.content for s in trace.steps if isinstance(s, MessageStep)]
    assert contents[:3] == ["a", "turn 1: 1", "b"]  # the agent caught it and replied anyway
    assert [(e.kind, e.turn) for e in trace.errors] == [("MockExhaustedError", 2)]
    assert [s.step for s in trace.steps] == list(range(1, len(trace.steps) + 1))


def test_run_cases_failed_trace_can_be_stored_and_reloaded(tmp_path: Path) -> None:
    runs = _runs(tmp_path, "bare", "input: a\nmocks: {}\n")

    result = asyncio.run(run_cases(runs, "agent:run", tmp_path)).results[0]
    path = save_trace(tmp_path, "r", result.run.run_id, result.trace)

    assert load_trace(path) == result.trace


@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, asyncio.CancelledError])
def test_run_cases_interrupt_keeps_finished_cases_and_marks_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, interrupt: type[BaseException]
) -> None:
    runs = _two_runs(tmp_path, "input: a\n", "input: b\n") + _runs(
        tmp_path, "c-third", "input: c\n"
    )
    real = trial_run.run_case_with_level
    calls: list[str] = []

    async def interrupt_on_second(
        run: CaseRun, target: str, project_dir: Path, *extra: object
    ) -> tuple[Trace, int]:
        calls.append(run.run_id)
        if len(calls) == 2:
            raise interrupt()
        return await real(run, target, project_dir)

    monkeypatch.setattr(trial_run, "run_case_with_level", interrupt_on_second)
    seen: list[str] = []

    report = asyncio.run(
        run_cases(runs, "agent:run", tmp_path, on_result=lambda r: seen.append(r.run.run_id))
    )

    assert report.interrupted
    assert [r.run.run_id for r in report.results] == ["a-first"]
    assert seen == ["a-first"]
    assert calls == ["a-first", "b-second"]
    assert report.aborted is None


def test_run_cases_without_interrupt_is_not_marked_interrupted(tmp_path: Path) -> None:
    report = asyncio.run(run_cases(_runs(tmp_path, "a-first", "input: a\n"), "agent:run", tmp_path))

    assert not report.interrupted
