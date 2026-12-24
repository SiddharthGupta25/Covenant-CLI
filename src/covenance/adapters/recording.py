"""The active run's record of tool calls and token usage (VL-25, VL-26, VL-27).

An adapter opens `recording(RunRecorder(...))` around one agent run. Inside it,
every `@tool` call is answered by the case's mocks (mocked mode) or by the real
function (live mode) and is noted here. The recorder rides a context variable,
so it follows the agent into worker threads and async tasks. Outside a run
there is no recorder and `@tool` functions behave as plain functions.

The first `RunFailure` is kept on the recorder even if the agent catches the
exception, so the adapter can still fail the whole run afterwards.
"""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import FrameType
from typing import Any

from covenance.core.limits import RunBudget
from covenance.core.mocks import MockedToolError, MockOutcome, MockState, RunFailure
from covenance.core.trace import TraceError

Clock = Callable[[], float]
WallClock = Callable[[], datetime]


def utc_now() -> datetime:
    """The current time, timezone-aware UTC."""
    return datetime.now(UTC)


Sleeper = Callable[[float], None]
AsyncSleeper = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class RecordedCall:
    """One finished tool call, before the adapter gives it a step number."""

    tool: str
    args: dict[str, Any]
    result: Any
    error: TraceError | None
    mocked: bool
    seconds: float
    at: datetime | None = None


class RunRecorder:
    """Collects tool calls for one run and answers them from mocks when given.

    `mocks=None` is live mode: real tools run. A `MockState` (even an empty one)
    is mocked mode: the real tool never runs.
    """

    def __init__(
        self,
        mocks: MockState | None = None,
        *,
        clock: Clock = time.perf_counter,
        sleep: Sleeper = time.sleep,
        async_sleep: AsyncSleeper = asyncio.sleep,
        wall_clock: WallClock = utc_now,
        budget: RunBudget | None = None,
    ) -> None:
        self._mocks = mocks
        self._budget = budget
        self._expired = False
        self._wall_clock = wall_clock
        self.clock = clock
        self.sleep = sleep
        self.async_sleep = async_sleep
        self.calls: list[RecordedCall] = []
        self.failure: RunFailure | None = None
        self.input_tokens = 0
        self.output_tokens = 0
        self.unmetered_calls = 0
        self._usage_lock = threading.Lock()  # an agent may call models in parallel

    def add_usage(self, input_tokens: int, output_tokens: int) -> None:
        """Add one model call's tokens. `record_usage` validates them first.

        The tokens are kept even when they pass the cost limit; the
        `CostLimitError` is then remembered on `failure` and raised.
        """
        with self._usage_lock:
            self.input_tokens += input_tokens
            self.output_tokens += output_tokens
            if self._budget is None:
                return
            try:
                self._budget.spend_tokens(input_tokens, output_tokens)
            except RunFailure as exc:
                self.failure = self.failure or exc
                raise

    def add_unmetered(self) -> None:
        """Count one model call that reported no usage."""
        with self._usage_lock:
            self.unmetered_calls += 1

    def mock_outcome(self, tool: str) -> MockOutcome | None:
        """The mocked outcome for the next call, or None when the real tool runs.

        None means live mode (no mocks at all) or a tool the case marks `live`;
        either way the caller runs the real function and records it as not
        mocked. Every call passes here before anything runs, so this is also
        where the run's limits stop a tool. Raises the `RunFailure` (limit
        passed, unmocked tool, exhausted sequence) after remembering it on
        `failure`.
        """
        try:
            if self._budget is not None:
                if self._expired:  # a call from an agent already abandoned
                    raise self._budget.time_error()
                self._budget.take_step()
            if self._mocks is None:
                return None
            outcome = self._mocks.next_outcome(tool)
        except RunFailure as exc:
            if self.failure is None:
                self.failure = exc
            raise
        return None if outcome.live else outcome

    def expire(self) -> None:
        """The run is out of time: refuse every later tool call and fail the run."""
        assert self._budget is not None  # only a budgeted run has a deadline
        self._expired = True
        if self.failure is None:
            self.failure = self._budget.time_error()

    def record_real(
        self,
        tool: str,
        args: dict[str, Any],
        started: float,
        *,
        result: Any = None,
        exc: Exception | None = None,
    ) -> None:
        """Note a call the real function handled; `exc` is what it raised, if anything."""
        error = None if exc is None else TraceError(kind=type(exc).__name__, message=str(exc))
        self._add(tool, args, started, result, error, mocked=False)

    def settle_mock(
        self, tool: str, args: dict[str, Any], started: float, outcome: MockOutcome
    ) -> Any:
        """Note a mocked call and return its result, or raise `MockedToolError`."""
        if outcome.error is not None:
            error = TraceError(kind="MockedToolError", message=outcome.error)
            self._add(tool, args, started, None, error, mocked=True)
            raise MockedToolError(outcome.error)
        self._add(tool, args, started, outcome.result, None, mocked=True)
        return outcome.result

    def _add(
        self,
        tool: str,
        args: dict[str, Any],
        started: float,
        result: Any,
        error: TraceError | None,
        *,
        mocked: bool,
    ) -> None:
        seconds = max(self.clock() - started, 0.0)
        at = self._wall_clock() - timedelta(seconds=seconds)  # when the call began
        self.calls.append(RecordedCall(tool, args, result, error, mocked, seconds, at))


@dataclass(frozen=True)
class ToolInfo:
    """What `@tool` declared about a function."""

    name: str
    changes_state: bool


_declarations: ContextVar[list[ToolInfo] | None] = ContextVar(
    "covenance_tool_declarations", default=None
)


_declaring_packages: set[str] = set()


def _note_declaring_packages() -> None:
    """Remember the top-level package of every module being imported right now.

    All of them, not only the function's own: a package that builds its tools
    with another package's factory must run again too.
    """
    frame: FrameType | None = sys._getframe()
    while frame is not None:
        name = frame.f_globals.get("__name__")
        if frame.f_code.co_name == "<module>" and isinstance(name, str):
            _declaring_packages.add(name.partition(".")[0])
        frame = frame.f_back


def declaring_packages() -> frozenset[str]:
    """Top-level packages whose import declared a `@tool`, over the whole process.

    `@tool` only runs when a module does, so these must be imported afresh for
    each run, or later runs would see no declarations.
    """
    return frozenset(_declaring_packages)


def declare_tool(info: ToolInfo) -> None:
    """Called by `@tool` when it decorates a function; noted only while collecting."""
    _note_declaring_packages()
    collected = _declarations.get()
    if collected is not None:
        collected.append(info)


@contextmanager
def collecting_declarations() -> Iterator[list[ToolInfo]]:
    """Gather every `@tool` declared inside the block, e.g. while an agent imports."""
    collected: list[ToolInfo] = []
    token = _declarations.set(collected)
    try:
        yield collected
    finally:
        _declarations.reset(token)


_current: ContextVar[RunRecorder | None] = ContextVar("covenance_run_recorder", default=None)

# Every run in progress in this process, for calls made where `_current` was not copied.
_active: list[RunRecorder] = []
_active_lock = threading.Lock()


def current_recorder() -> RunRecorder | None:
    """The recorder of the run in progress, or None outside a run."""
    return _current.get()


@contextmanager
def recording(recorder: RunRecorder) -> Iterator[RunRecorder]:
    """Make `recorder` the active one for the duration of the block."""
    token = _current.set(recorder)
    with _active_lock:
        _active.append(recorder)
    try:
        yield recorder
    finally:
        with _active_lock:
            _active.remove(recorder)
        _current.reset(token)


def note_unmetered_call() -> None:
    """Count a model call whose usage is lost; outside a run, nothing.

    Without a recorder in this context (a thread the agent started itself) the
    call cannot be tied to a run, so every run in progress is marked: a doubt may
    only take a `kept` away, never give one.
    """
    recorder = current_recorder()
    if recorder is not None:
        recorder.add_unmetered()
        return
    with _active_lock:
        running = tuple(_active)
    for run in running:
        run.add_unmetered()
