"""Run one case against the agent and return its trace (VL-19, VL-47).

Each `CaseRun` gets its own `PythonAdapter` and its own `MockState`, so one
case never sees another's mocks or sequence positions. The turns of a
multi-turn case share the `MockState` and the agent `session`, so a sequence
continues across turns. Python agents are re-imported on every turn (the
adapter isolates process state), so only `session` carries over.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from covenant.adapters.python_adapter import PythonAdapter
from covenant.core.case_schema import MockSpec
from covenant.core.mocks import MockState
from covenant.core.trace import Trace
from covenant.services.trial_expand import CaseRun


def case_mocks(run: CaseRun) -> dict[str, MockSpec] | None:
    """The case's mocks, or None (live mode) when the case has no `mocks:` key.

    An explicit empty `mocks: {}` is mocked mode with nothing mocked, so any
    tool call fails the run; a missing key means the author wants real tools.
    """
    model = run.case.model
    return model.mocks if "mocks" in model.model_fields_set else None


async def run_case(run: CaseRun, target: str, project_dir: Path) -> Trace:
    """Send the run's messages in order and return one trace for the whole case.

    Raises `AdapterError` (agent cannot be loaded) or `RunFailure` (unmocked
    tool, exhausted sequence) unchanged; the caller decides how to report them.
    An agent that raises ends the conversation early: later turns are not sent,
    and the error is in the returned trace.
    """
    mocks = case_mocks(run)
    adapter = PythonAdapter(target, project_dir, mocks=mocks)
    state = None if mocks is None else MockState(mocks)
    session: dict[str, Any] = {}
    traces: list[Trace] = []
    for message in run.messages:
        trace = await adapter.run(message, mock_state=state, session=session)
        traces.append(trace)
        if trace.errors:
            break
    return Trace.join(traces)
