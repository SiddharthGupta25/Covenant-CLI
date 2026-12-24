"""`covenance.record_usage` puts an agent's token counts on the trace (VL-25)."""

from __future__ import annotations

import asyncio
import textwrap
from pathlib import Path

import pytest

from covenance import record_usage
from covenance.adapters.python_adapter import PythonAdapter
from covenance.core.limits import RunBudget
from covenance.core.mocks import RunFailure
from covenance.core.trace import Trace

_AGENT = """\
import asyncio

import covenance

def run(message, session):
    covenance.record_usage(input_tokens=100, output_tokens=20)
    covenance.record_usage(input_tokens=5, output_tokens=1)
    return "ok"

async def run_async(message, session):
    await asyncio.to_thread(covenance.record_usage, input_tokens=7, output_tokens=3)
    return "ok"

def raises(message, session):
    covenance.record_usage(input_tokens=11, output_tokens=2)
    raise ValueError("boom")

async def slow(message, session):
    covenance.record_usage(input_tokens=13, output_tokens=4)
    await asyncio.sleep(5)
    return "ok"

def silent(message, session):
    return "ok"
"""


def _adapter(root: Path, function: str) -> PythonAdapter:
    (root / "agent.py").write_text(textwrap.dedent(_AGENT), encoding="utf-8")
    return PythonAdapter(f"agent:{function}", root)


def _tokens(trace: Trace) -> tuple[int, int]:
    return trace.usage.input_tokens, trace.usage.output_tokens


@pytest.mark.parametrize(
    "function, expected",
    [
        ("run", (105, 21)),  # calls add up
        ("run_async", (7, 3)),  # followed into a worker thread
        ("raises", (11, 2)),  # kept when the turn fails
        ("silent", (0, 0)),
    ],
)
def test_run_records_reported_tokens(
    tmp_path: Path, function: str, expected: tuple[int, int]
) -> None:
    trace = asyncio.run(_adapter(tmp_path, function).run("hi"))

    assert _tokens(trace) == expected


def test_run_starts_each_run_from_zero(tmp_path: Path) -> None:
    adapter = _adapter(tmp_path, "run")
    asyncio.run(adapter.run("hi"))

    trace = asyncio.run(adapter.run("hi"))

    assert _tokens(trace) == (105, 21)


def test_run_timed_out_turn_keeps_tokens(tmp_path: Path) -> None:
    budget = RunBudget(max_steps=5, max_seconds=0.2)

    with pytest.raises(RunFailure) as caught:
        asyncio.run(_adapter(tmp_path, "slow").run("hi", budget=budget))

    assert caught.value.trace is not None
    assert _tokens(caught.value.trace) == (13, 4)


def test_record_usage_outside_a_run_does_nothing() -> None:
    record_usage(input_tokens=1, output_tokens=1)


@pytest.mark.parametrize(
    "input_tokens, output_tokens, error, message",
    [
        (-1, 0, ValueError, "input_tokens"),
        (0, -1, ValueError, "output_tokens"),
        (1.5, 0, TypeError, "input_tokens"),
        (0, True, TypeError, "output_tokens"),
        (None, 0, TypeError, "input_tokens"),
    ],
)
def test_record_usage_bad_count_raises(
    input_tokens: int, output_tokens: int, error: type[Exception], message: str
) -> None:
    with pytest.raises(error, match=message):
        record_usage(input_tokens=input_tokens, output_tokens=output_tokens)
