"""Model calls whose token usage is missing are counted, never ignored (#54)."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

from covenance.adapters.python_adapter import PythonAdapter
from covenance.adapters.recording import RunRecorder, note_unmetered_call, recording
from covenance.core.trace import Trace, Usage

_AGENT = """\
from covenance.adapters.recording import note_unmetered_call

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


_THREADED = """\
import threading

from covenance import record_usage

def run(message):
    thread = threading.Thread(target=record_usage, kwargs={"input_tokens": 5, "output_tokens": 1})
    thread.start()
    thread.join()
    return "ok"
"""


def test_record_usage_on_a_thread_without_the_context_marks_the_run(tmp_path: Path) -> None:
    (tmp_path / "agent.py").write_text(_THREADED, encoding="utf-8")

    trace = asyncio.run(PythonAdapter("agent:run", tmp_path).run("hi"))

    assert (trace.usage.input_tokens, trace.usage.unmetered_calls) == (0, 1)


def test_note_unmetered_call_after_a_run_ended_leaves_it_alone() -> None:
    recorder = RunRecorder()
    with recording(recorder):
        pass

    thread = threading.Thread(target=note_unmetered_call)
    thread.start()
    thread.join()

    assert recorder.unmetered_calls == 0


def test_note_unmetered_call_without_context_marks_every_active_run() -> None:
    first, second = RunRecorder(), RunRecorder()

    with recording(first), recording(second):
        thread = threading.Thread(target=note_unmetered_call)
        thread.start()
        thread.join()

    assert (first.unmetered_calls, second.unmetered_calls) == (1, 1)
