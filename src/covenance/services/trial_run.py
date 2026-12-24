"""Run one case against the agent and return its trace (VL-19, VL-47).

Each `CaseRun` gets its own `PythonAdapter` and its own `MockState`, so one
case never sees another's mocks or sequence positions. The turns of a
multi-turn case share the `MockState` and the agent `session`, so a sequence
continues across turns. Python agents are re-imported on every turn (the
adapter isolates process state), so only `session` carries over.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from covenance.adapters.base import AdapterError
from covenance.adapters.python_adapter import PythonAdapter, ToolCheck
from covenance.core.case_schema import MockSpec
from covenance.core.exit_codes import ExitCode
from covenance.core.limits import CostLimit, RunBudget
from covenance.core.mocks import MockState, RunFailure
from covenance.core.project_schema import Limits
from covenance.core.trace import Trace
from covenance.services.trial_expand import CaseRun


def case_mocks(run: CaseRun) -> dict[str, MockSpec] | None:
    """The case's mocks, or None (live mode) when the case has no `mocks:` key.

    An explicit empty `mocks: {}` is mocked mode with nothing mocked, so any
    tool call fails the run; a missing key means the author wants real tools.
    """
    model = run.case.model
    return model.mocks if "mocks" in model.model_fields_set else None


def _budget(limits: Limits) -> RunBudget:
    """A fresh budget for one case. Cost is limited only when both prices are set."""
    cost = None
    if limits.input_per_1k is not None and limits.output_per_1k is not None:
        cost = CostLimit(limits.max_cost_usd, limits.input_per_1k, limits.output_per_1k)
    return RunBudget(limits.max_steps, limits.max_seconds, cost)


async def run_case(run: CaseRun, target: str, project_dir: Path) -> Trace:
    """`run_case_with_level` without the level, for callers that only need the trace."""
    return (await run_case_with_level(run, target, project_dir))[0]


async def run_case_with_level(
    run: CaseRun,
    target: str,
    project_dir: Path,
    check_tools: ToolCheck | None = None,
    limits: Limits | None = None,
) -> tuple[Trace, int]:
    """Send the run's messages in order; return one trace for the whole case and its level.

    The level is what the adapter reached over all turns (1 answers, 2 traced,
    3 controlled); a `RunFailure` carries it on its `level`.

    Raises `AdapterError` (agent cannot be loaded) or `RunFailure` (unmocked
    tool, exhausted sequence, a limit passed) unchanged; the caller decides how
    to report them.
    Whatever `check_tools` raises also passes through, before the agent is called.
    A `RunFailure` carries the whole conversation so far on its `trace`.
    An agent that raises does not stop the conversation: its error is recorded
    in the returned trace and the remaining turns are still sent.
    """
    mocks = case_mocks(run)
    adapter = PythonAdapter(target, project_dir, mocks=mocks, check_tools=check_tools)
    state = None if mocks is None else MockState(mocks)
    session: dict[str, Any] = {}
    budget = None if limits is None else _budget(limits)
    traces: list[Trace] = []
    for message in run.messages:
        try:
            trace = await adapter.run(message, mock_state=state, session=session, budget=budget)
        except RunFailure as failure:
            if failure.trace is not None:
                failure.trace = Trace.join([*traces, failure.trace])
            failure.level = adapter.level
            raise
        traces.append(trace)
    return Trace.join(traces), adapter.level


@dataclass(frozen=True)
class CaseResult:
    """Outcome of one run: its trace, and the infrastructure failure that ended it, if any."""

    run: CaseRun
    trace: Trace
    failure: str | None = None
    """Why the run stopped early (unmocked tool, exhausted sequence); None when it completed.

    The trace then holds everything up to that point, ending with the failure as an error.
    """
    level: int = 1
    """The connection level reached (1 answers, 2 traced, 3 controlled)."""


@dataclass(frozen=True)
class TrialReport:
    """What `run_cases` did. Verdicts are worked out later from each result."""

    results: tuple[CaseResult, ...]
    aborted: str | None = None
    """Set when the agent could not be loaded at all; the remaining cases were not run."""
    interrupted: bool = False
    """True when the user interrupted the run (Ctrl-C); `results` holds the runs that finished."""

    @property
    def exit_code(self) -> ExitCode:
        """4 if any run failed or the run was aborted, else 0."""
        failed = self.aborted is not None or any(r.failure is not None for r in self.results)
        return ExitCode.ENVIRONMENT_FAILURE if failed else ExitCode.OK


async def run_cases(
    runs: Sequence[CaseRun],
    target: str,
    project_dir: Path,
    on_result: Callable[[CaseResult], None] | None = None,
    check_tools: ToolCheck | None = None,
    limits: Limits | None = None,
) -> TrialReport:
    """Run every case in order, treating infrastructure failures per their scope.

    A `RunFailure` belongs to one case: it is recorded with its partial trace
    and the next case runs.
    An `AdapterError` means the agent cannot be loaded, which holds for every
    case, so the run stops there and the remaining cases are not attempted.
    An interrupt (Ctrl-C) stops the run too: the case in progress is dropped,
    finished ones are kept and the report is marked `interrupted`.
    `on_result` is called with each finished case, so callers can store it at once.
    """
    results: list[CaseResult] = []

    def finish(result: CaseResult) -> None:
        results.append(result)
        if on_result is not None:
            on_result(result)

    for run in runs:
        try:
            trace, level = await run_case_with_level(run, target, project_dir, check_tools, limits)
        except RunFailure as exc:
            finish(CaseResult(run, exc.trace or Trace(), str(exc), exc.level))
        except AdapterError as exc:
            return TrialReport(tuple(results), aborted=str(exc))
        except (KeyboardInterrupt, asyncio.CancelledError):
            # `asyncio.run` turns Ctrl-C into a cancel of this task; ending normally lets
            # the caller store what finished instead of losing it to the unwinding.
            return TrialReport(tuple(results), interrupted=True)
        else:
            finish(CaseResult(run, trace, level=level))
    return TrialReport(tuple(results))
