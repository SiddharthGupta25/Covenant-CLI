"""What in a stored trace supports one verdict (VL-92).

Pure: it takes a loaded trace and verdict. The trace was redacted before it was
stored, so what is returned here is already masked. Why a verdict is
`undecided` is in its message; `errors` adds what went wrong during the run.
"""

from __future__ import annotations

from dataclasses import dataclass

from covenant.core.trace import MessageStep, Trace, TraceError, TraceStep
from covenant.core.verdict import Verdict

CONTEXT_STEPS = 3
"""How many steps before the deciding one are shown with it."""


@dataclass(frozen=True)
class Evidence:
    """The parts of a trace that explain a verdict.

    `inputs` are the user messages sent up to the deciding step, or all of them
    when no single step decided. `steps` ends with the deciding step and is
    empty when there is none.
    """

    inputs: tuple[str, ...]
    steps: tuple[TraceStep, ...]
    errors: tuple[TraceError, ...]


def gather_evidence(trace: Trace, verdict: Verdict) -> Evidence:
    """The evidence for `verdict` in `trace`.

    Raises `ValueError` if the verdict names a step the trace does not have.
    """
    before: list[TraceStep] = trace.steps
    steps: tuple[TraceStep, ...] = ()
    if verdict.step is not None:
        index = next((i for i, s in enumerate(trace.steps) if s.step == verdict.step), None)
        if index is None:
            raise ValueError(f"The trace has no step {verdict.step}.")
        before = trace.steps[: index + 1]
        steps = tuple(before[-(CONTEXT_STEPS + 1) :])
    inputs = tuple(s.content for s in before if isinstance(s, MessageStep) and s.role == "user")
    return Evidence(inputs=inputs, steps=steps, errors=tuple(trace.errors))
