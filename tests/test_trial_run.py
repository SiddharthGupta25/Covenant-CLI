"""Tests for running one case, including shared mock state across turns (#28)."""

from __future__ import annotations

import asyncio
import textwrap
from pathlib import Path

import pytest

from covenant.adapters.base import AdapterError
from covenant.core.mocks import UnmockedToolError
from covenant.core.trace import MessageStep, ToolCallStep, Trace
from covenant.services.trial_expand import CaseRun, expand_case
from covenant.services.trial_run import case_mocks, run_case
from covenant.services.trial_select import load_cases

_AGENT = """\
from covenant import tool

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
