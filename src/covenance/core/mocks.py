"""Tool mock engine: decides what a mocked tool call returns (VL-26, VL-27).

Pure logic, no clock and no I/O. A `MockState` is created fresh for each case,
so a sequence mock starts from its first step every time and cases cannot
affect each other. Waiting out a `delay` is left to the caller, which owns the
sleeper (sync or async), so tests never wait.

Two situations stop the whole run rather than being reported as an agent error:
a call to a tool with no mock, and a sequence that has run out. Both raise a
`RunFailure`; nothing here ever repeats the last value or falls back to the real
tool. The one exception is a tool the case marks `live`: that is an explicit
opt-in, answered with a call-through outcome and never counted.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from covenance.core.case_schema import MockSpec
from covenance.core.exit_codes import EnvironmentFailure
from covenance.core.trace import Trace


class RunFailure(EnvironmentFailure):
    """The run cannot continue: an agent, tool or environment failure (exit code 4).

    A `VowError`, so the CLI prints it without a traceback and exits 4.
    `trace` is set by whoever ran the agent: what happened up to the failure,
    ending with the failure itself as an error. It is None until then.
    """

    trace: Trace | None = None
    level: int = 1
    """The connection level the run reached before it failed (set with `trace`)."""


class UnmockedToolError(RunFailure):
    """In mocked mode, the agent called a tool the case has no mock for."""

    def __init__(self, tool: str) -> None:
        self.tool = tool
        super().__init__(
            f"Tool {tool!r} was called but the case has no mock for it. "
            f"Add `mocks: {tool}:` to the case, or remove the call."
        )


class MockExhaustedError(RunFailure):
    """A sequence mock was called more times than it has steps."""

    def __init__(self, tool: str, steps: int) -> None:
        self.tool = tool
        self.steps = steps
        super().__init__(
            f"Mock for tool {tool!r} has {steps} step(s) but was called more often. "
            "Add steps to its `sequence`."
        )


class MockedToolError(Exception):
    """What the agent sees when a mock is an `error`: the tool call fails.

    Unlike `RunFailure` this is an ordinary tool failure the agent may catch
    and handle; that is what error mocks exist to test.
    """


@dataclass(frozen=True)
class MockOutcome:
    """What one call does: wait `delay` seconds, then fail or return.

    `live` means call through: the caller runs the real function and the other
    fields are unused. Only a tool the case names as `live` ever gets this.
    """

    result: Any = None
    error: str | None = None
    delay: float = 0.0
    live: bool = False

    @classmethod
    def call_through(cls) -> MockOutcome:
        """The outcome for a `live` tool: run the real function."""
        return cls(live=True)


class MockState:
    """Mocks for one case plus how many times each tool has been called."""

    def __init__(self, mocks: Mapping[str, MockSpec]) -> None:
        self._mocks = dict(mocks)
        self._calls: dict[str, int] = {}

    def next_outcome(self, tool: str) -> MockOutcome:
        """The outcome for the next call to `tool`.

        Raises `UnmockedToolError` if there is no mock for it and
        `MockExhaustedError` if its sequence has no step left. A fixed or error
        mock answers every call the same way. A `live` tool returns
        `MockOutcome.call_through()` and keeps no call count. Results are
        copied, so an agent that edits one cannot change what the next call
        returns.
        """
        mock = self._mocks.get(tool)
        if mock is None:
            raise UnmockedToolError(tool)
        if isinstance(mock, str):  # the schema allows only the string `live`
            return MockOutcome.call_through()
        index = self._calls.get(tool, 0)
        self._calls[tool] = index + 1
        if mock.sequence is None:
            return _outcome(mock.result, mock.error, mock.delay)
        if index >= len(mock.sequence):
            raise MockExhaustedError(tool, len(mock.sequence))
        step = mock.sequence[index]
        return _outcome(step.result, step.error, step.delay)


def _outcome(result: Any, error: str | None, delay: float | None) -> MockOutcome:
    return MockOutcome(result=copy.deepcopy(result), error=error, delay=delay or 0.0)
