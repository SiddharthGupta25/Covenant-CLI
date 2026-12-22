"""Model calls whose token usage is missing are counted, never ignored (#54)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from covenant.adapters.python_adapter import PythonAdapter
from covenant.adapters.recording import RunRecorder, note_unmetered_call, recording
from covenant.core.trace import Trace, Usage

_AGENT = """\
from covenant.adapters.recording import note_unmetered_call

def run(message):
    note_unmetered_call()
    note_unmetered_call()
    return "ok"
"""


def test_note_unmetered_call_in_a_run_is_counted() -> None:
    recorder = RunRecorder()

    with recording(recorder):
        note_unmetered_call()

    assert recorder.unmetered_calls == 1


def test_note_unmetered_call_outside_a_run_does_nothing() -> None:
    note_unmetered_call()


def test_run_puts_unmetered_calls_on_the_trace(tmp_path: Path) -> None:
    (tmp_path / "agent.py").write_text(_AGENT, encoding="utf-8")

    trace = asyncio.run(PythonAdapter("agent:run", tmp_path).run("hi"))

    assert trace.usage.unmetered_calls == 2


def test_join_sums_unmetered_calls_over_turns() -> None:
    parts = [Trace(usage=Usage(unmetered_calls=1)), Trace(usage=Usage(unmetered_calls=2))]

    assert Trace.join(parts).usage.unmetered_calls == 3
