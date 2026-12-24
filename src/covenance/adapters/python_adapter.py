"""Python adapter: call `module:function` as `run(message, session) -> str` (VL-23, VL-47).

Each run starts clean: the target module (and anything it imports for the first
time) is loaded fresh and dropped afterwards, `session` is a new dict, and the
working directory, environment variables and `sys.path` are restored on exit.
Those are process-wide, so runs through one adapter must not overlap; cases run
one after another until concurrency arrives.
"""

from __future__ import annotations

import asyncio
import contextvars
import importlib
import inspect
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future
from pathlib import Path
from typing import Any

from covenance.adapters.base import AdapterError
from covenance.adapters.isolation import isolated_process_state
from covenance.adapters.recording import (
    AsyncSleeper,
    RunRecorder,
    Sleeper,
    ToolInfo,
    WallClock,
    collecting_declarations,
    recording,
    utc_now,
)
from covenance.core.case_schema import LIVE, MockSpec
from covenance.core.levels import derive_level
from covenance.core.limits import RunBudget
from covenance.core.mocks import MockState, RunFailure
from covenance.core.trace import MessageStep, ToolCallStep, Trace, TraceError, Usage

Clock = Callable[[], float]
ToolCheck = Callable[[Sequence[ToolInfo]], None]


def _split_target(target: str) -> tuple[str, str]:
    module, sep, function = target.partition(":")
    if not sep or not module or not function:
        raise AdapterError(f"Agent target {target!r} must look like `module:function`.")
    return module, function


def _takes_session(function: Callable[..., Any]) -> bool:
    """True if `function` accepts `(message, session)`; False if only `(message)`.

    Raises TypeError when it accepts neither. A signature that cannot be
    inspected (some builtins) is assumed to take both.
    """
    try:
        signature = inspect.signature(function)
    except ValueError:
        return True
    try:
        signature.bind("message", {})
    except TypeError:
        signature.bind("message")
        return False
    return True


def _check_signature(target: str, function: Callable[..., Any]) -> None:
    try:
        _takes_session(function)
    except TypeError as exc:
        raise AdapterError(
            f"{target!r} must accept (message) or (message, session), "
            f"like `run(message, session) -> str`: {exc}"
        ) from exc


def _load(target: str) -> Callable[..., Any]:
    """Import the target function and check its signature."""
    module_name, function_name = _split_target(target)
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise AdapterError(f"Cannot import module {module_name!r}: {exc}") from exc
    except Exception as exc:  # user code ran at import time and failed
        raise AdapterError(f"Importing {module_name!r} raised {type(exc).__name__}: {exc}") from exc
    function = getattr(module, function_name, None)
    if function is None:
        raise AdapterError(f"Module {module_name!r} has no function {function_name!r}.")
    if not callable(function):
        raise AdapterError(f"{target!r} is not callable.")
    _check_signature(target, function)
    return function  # type: ignore[no-any-return]


async def _in_daemon_thread(function: Callable[..., Any], *args: Any) -> Any:
    """`asyncio.to_thread`, except that an interrupt does not wait for the call to end.

    `asyncio.run` and interpreter exit both join the default executor's threads,
    so Ctrl-C would stay silent until the agent returned. A daemon thread is
    abandoned instead: it dies with the process, possibly part way through a tool.
    """
    context = contextvars.copy_context()  # carries the run recorder into the thread
    done: Future[Any] = Future()

    def work() -> None:
        if not done.set_running_or_notify_cancel():
            return
        try:
            done.set_result(context.run(function, *args))
        except BaseException as exc:  # handed to the awaiting coroutine
            done.set_exception(exc)

    threading.Thread(target=work, name="covenance-agent", daemon=True).start()
    return await asyncio.wrap_future(done)


async def _call(function: Callable[..., Any], args: tuple[Any, ...]) -> Any:
    """Call a sync or async agent, keeping a blocking one off the caller's event loop."""
    if inspect.iscoroutinefunction(function):
        return await function(*args)
    result = await _in_daemon_thread(function, *args)
    return await result if inspect.isawaitable(result) else result


def _charge(recorder: RunRecorder, budget: RunBudget, seconds: float, replied: bool) -> None:
    """Count the finished turn against the budget; the first limit passed fails the run."""
    try:
        budget.spend_seconds(seconds)
        if replied:
            budget.take_step()
    except RunFailure as exc:
        recorder.failure = recorder.failure or exc


def _state_for(mocks: Mapping[str, MockSpec] | None, given: MockState | None) -> MockState | None:
    """No state in live mode; otherwise the caller's state, or a fresh one."""
    if mocks is None:
        return None
    return given if given is not None else MockState(mocks)


class PythonAdapter:
    """Runs a Python agent function and records one run as a `Trace`."""

    def __init__(
        self,
        target: str,
        project_dir: Path,
        clock: Clock = time.perf_counter,
        *,
        mocks: Mapping[str, MockSpec] | None = None,
        sleep: Sleeper = time.sleep,
        async_sleep: AsyncSleeper = asyncio.sleep,
        check_tools: ToolCheck | None = None,
        wall_clock: WallClock = utc_now,
    ) -> None:
        """`mocks=None` runs real tools; a mapping (even empty) is mocked mode.

        Build one adapter per case: mock state (sequence positions) is created
        fresh for every `run` unless the caller passes one in, so nothing
        carries over between runs by default. A multi-turn case passes the same
        `MockState` and `session` to each turn's `run`.

        `check_tools` is called with the `@tool` declarations found while the
        agent imported, before the agent is called. Whatever it raises stops
        the run there, so a bad declaration never lets a tool execute.
        """
        self._check_tools = check_tools
        self._declared: tuple[ToolInfo, ...] = ()
        self._recorded_calls = False
        self._target = target
        self._project_dir = project_dir
        self._clock = clock
        self._wall_clock = wall_clock
        self._mocks = mocks
        self._sleep = sleep
        self._async_sleep = async_sleep

    @property
    def declared_tools(self) -> tuple[ToolInfo, ...]:
        """The `@tool` declarations seen when the agent last loaded (empty before a run)."""
        return self._declared

    @property
    def level(self) -> int:
        """The connection level reached so far (VL-33): 1 answers, 2 traced, 3 controlled.

        Recording counts once a `@tool` was declared when the agent loaded or a
        call was recorded. Control also needs mocked mode with at least one tool
        not passed through as `live` (an empty mapping controls every tool, by
        refusing them all). Before the first run nothing is known, so 1.
        """
        mocks = self._mocks
        controlled = mocks is not None and (not mocks or any(m != LIVE for m in mocks.values()))
        return derive_level(
            instrumented=bool(self._declared) or self._recorded_calls, controlled=controlled
        )

    async def run(
        self,
        message: str,
        *,
        mock_state: MockState | None = None,
        session: dict[str, Any] | None = None,
        budget: RunBudget | None = None,
    ) -> Trace:
        """Call the agent once. Exceptions it raises are recorded, not propagated.

        `mock_state` and `session` default to fresh ones. Pass the same objects
        to successive calls to run the turns of one conversation: sequence
        mocks then continue where the last turn stopped and the agent sees its
        earlier session data. `mock_state` is ignored in live mode.

        `budget` holds the case's limits, shared by its turns. A tool call past
        the step limit is refused before it runs. A turn past the time limit is
        abandoned: an async agent is cancelled, a sync one is left on its daemon
        thread, where later tool calls are refused.

        Raises `RunFailure` (a limit passed, an unmocked tool call or an
        exhausted mock sequence) even if the agent caught it: that failure ends the run. The
        trace up to that point, with the failure as its last error, is on the
        exception's `trace`, so a failed run can still be stored and reported.
        """
        recorder = RunRecorder(
            _state_for(self._mocks, mock_state),
            clock=self._clock,
            sleep=self._sleep,
            async_sleep=self._async_sleep,
            wall_clock=self._wall_clock,
            budget=budget,
        )
        started_at = self._wall_clock()
        with isolated_process_state(self._project_dir):
            with collecting_declarations() as declared:
                function = _load(self._target)
            self._declared = tuple(declared)
            if self._check_tools is not None:
                self._check_tools(self._declared)
            args: tuple[Any, ...] = (
                (message, {} if session is None else session)
                if _takes_session(function)
                else (message,)
            )
            started = self._clock()
            error: TraceError | None = None
            reply: str | None = None
            deadline = asyncio.timeout(None if budget is None else budget.remaining_seconds)
            try:
                with recording(recorder):
                    async with deadline:
                        result = await _call(function, args)
            except Exception as exc:
                if deadline.expired():
                    recorder.expire()
                elif not isinstance(exc, RunFailure):  # a RunFailure is recorded below
                    error = TraceError(kind=type(exc).__name__, message=str(exc))
            else:
                if isinstance(result, str):
                    reply = result
                else:
                    error = TraceError(
                        kind="InvalidReturn",
                        message=f"Agent returned {type(result).__name__}, expected str.",
                    )
            self._recorded_calls = self._recorded_calls or bool(recorder.calls)
            seconds = max(self._clock() - started, 0.0)
            if budget is not None:
                _charge(recorder, budget, seconds, reply is not None)
            finished_at = self._wall_clock()

        steps: list[MessageStep | ToolCallStep] = [
            MessageStep(step=1, role="user", content=message, at=started_at)
        ]
        for call in recorder.calls:
            steps.append(
                ToolCallStep(
                    step=len(steps) + 1,
                    tool=call.tool,
                    args=call.args,
                    result=call.result,
                    error=call.error,
                    mocked=call.mocked,
                    at=call.at,
                    seconds=call.seconds,
                )
            )
        if reply is not None:
            steps.append(
                MessageStep(
                    step=len(steps) + 1,
                    role="assistant",
                    content=reply,
                    at=finished_at,
                    seconds=seconds,
                )
            )
        errors = [error] if error is not None else []
        failure = recorder.failure
        if failure is not None:
            errors.append(TraceError(kind=type(failure).__name__, message=str(failure)))
        trace = Trace(
            started_at=started_at,
            steps=list(steps),
            errors=errors,
            usage=Usage(
                input_tokens=recorder.input_tokens,
                output_tokens=recorder.output_tokens,
                seconds=seconds,
                unmetered_calls=recorder.unmetered_calls,
            ),
        )
        if failure is not None:
            failure.trace = trace
            raise failure
        return trace
