"""Tests for the trace evidence behind a verdict (#42, B.3)."""

from __future__ import annotations

import pytest

from covenance.core.trace import MessageStep, ToolCallStep, Trace, TraceError, TraceStep
from covenance.core.verdict import Verdict, broken, undecided
from covenance.services.explain_evidence import gather_evidence


def _broken(step: int | None) -> Verdict:
    return broken(promise="p", case="a", check="max_calls", message="m", step=step)


def _conversation() -> Trace:
    """Two turns: user, two calls, reply (steps 1-4), then user, two calls, reply (5-8)."""
    steps: list[TraceStep] = []
    for turn, question in enumerate(("first", "second")):
        start = turn * 4
        steps += [
            MessageStep(step=start + 1, role="user", content=question),
            ToolCallStep(step=start + 2, tool="look"),
            ToolCallStep(step=start + 3, tool="pay"),
            MessageStep(step=start + 4, role="assistant", content="done"),
        ]
    return Trace(steps=steps)


@pytest.mark.parametrize(
    ("step", "shown", "inputs"),
    [
        (1, [1], ("first",)),
        (3, [1, 2, 3], ("first",)),
        (4, [1, 2, 3, 4], ("first",)),
        (7, [4, 5, 6, 7], ("first", "second")),
    ],
)
def test_gather_evidence_deciding_step_comes_with_the_steps_before_it(
    step: int, shown: list[int], inputs: tuple[str, ...]
) -> None:
    evidence = gather_evidence(_conversation(), _broken(step), 3)

    assert [s.step for s in evidence.steps] == shown
    assert evidence.inputs == inputs


@pytest.mark.parametrize(
    ("context_steps", "shown"), [(0, [7]), (1, [6, 7]), (20, [1, 2, 3, 4, 5, 6, 7])]
)
def test_gather_evidence_context_steps_bounds_the_steps_before(
    context_steps: int, shown: list[int]
) -> None:
    evidence = gather_evidence(_conversation(), _broken(7), context_steps)

    assert [s.step for s in evidence.steps] == shown


def test_gather_evidence_no_deciding_step_gives_all_inputs_and_no_steps() -> None:
    evidence = gather_evidence(_conversation(), _broken(None), 3)

    assert evidence.steps == ()
    assert evidence.inputs == ("first", "second")


def test_gather_evidence_undecided_keeps_the_run_errors() -> None:
    error = TraceError(kind="RuntimeError", message="boom", turn=1)
    trace = Trace(steps=[MessageStep(step=1, role="user", content="hi")], errors=[error])
    verdict = undecided(promise="p", case="a", check="contains", message="no reply")

    evidence = gather_evidence(trace, verdict, 3)

    assert evidence.errors == (error,)


def test_gather_evidence_empty_trace_is_empty() -> None:
    evidence = gather_evidence(Trace(), _broken(None), 3)

    assert (evidence.inputs, evidence.steps, evidence.errors) == ((), (), ())


def test_gather_evidence_unknown_step_raises() -> None:
    with pytest.raises(ValueError, match="no step 99"):
        gather_evidence(_conversation(), _broken(99), 3)
