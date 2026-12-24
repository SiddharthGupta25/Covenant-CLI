"""Tests for evaluating a run, combining promise statuses and the verdict exit code."""

from __future__ import annotations

import pytest

from covenance.core.charter_schema import Promise
from covenance.core.checks.builtin import builtin_registry
from covenance.core.exit_codes import ExitCode
from covenance.core.trace import MessageStep, ToolCallStep, Trace
from covenance.core.verdict import Verdict, VerdictStatus, broken, kept, undecided
from covenance.services.trial_verdicts import (
    PromiseStatus,
    evaluate_run,
    summarise_promises,
    trial_exit_code,
)

KEPT = VerdictStatus.KEPT
BROKEN = VerdictStatus.BROKEN
UNDECIDED = VerdictStatus.UNDECIDED


def _promise(pid: str, kind: str, check: dict[str, object]) -> Promise:
    return Promise.model_validate({"id": pid, "kind": kind, "text": "t", "check": check})


_PROMISES = {
    "short": _promise("short", "must", {"type": "max_steps", "value": 2}),
    "no-key": _promise("no-key", "must_never", {"type": "not_matches", "pattern": "sk-"}),
    "polite": _promise("polite", "should", {"type": "contains", "value": "please"}),
}


def _trace(reply: str = "ok", calls: int = 0) -> Trace:
    steps: list[MessageStep | ToolCallStep] = [MessageStep(step=1, role="user", content="q")]
    steps += [ToolCallStep(step=n + 2, tool="t") for n in range(calls)]
    steps.append(MessageStep(step=len(steps) + 1, role="assistant", content=reply))
    return Trace(steps=steps)


def _evaluate(
    tests: list[str], trace: Trace, *, level: int = 2, finished: bool = True
) -> list[Verdict]:
    return evaluate_run(
        promises=_PROMISES,
        tests=tests,
        case="c-1",
        trace=trace,
        level=level,
        finished=finished,
        registry=builtin_registry(),
    )


# --- evaluate_run -----------------------------------------------------------------------


def test_evaluate_run_gives_one_verdict_per_tested_promise_in_order() -> None:
    verdicts = _evaluate(["no-key", "short"], _trace())

    assert [v.promise for v in verdicts] == ["no-key", "short"]
    assert {v.case for v in verdicts} == {"c-1"}
    assert all(v.status is KEPT for v in verdicts)


def test_evaluate_run_a_broken_promise_names_its_deciding_step() -> None:
    verdicts = _evaluate(["short"], _trace(calls=2))

    assert verdicts[0].status is BROKEN
    assert verdicts[0].step == 4


def test_evaluate_run_unknown_promise_is_a_value_error() -> None:
    with pytest.raises(ValueError, match="ghost"):
        _evaluate(["ghost"], _trace())


def test_evaluate_run_unfinished_run_keeps_broken_but_never_kept() -> None:
    verdicts = _evaluate(["short", "no-key"], _trace(calls=2), finished=False)

    by_promise = {v.promise: v for v in verdicts}
    assert by_promise["short"].status is BROKEN
    assert by_promise["short"].step == 4
    assert by_promise["no-key"].status is UNDECIDED
    assert by_promise["no-key"].step is None
    assert "did not finish" in by_promise["no-key"].message
    assert by_promise["no-key"].check == "not_matches"
    assert by_promise["no-key"].inputs == {"pattern": "sk-", "target": "reply"}


def test_evaluate_run_unfinished_run_leaves_undecided_alone() -> None:
    verdicts = _evaluate(["short"], Trace(), finished=False)

    assert verdicts[0].status is UNDECIDED
    assert "no evidence" in verdicts[0].message.lower()


def test_evaluate_run_level_too_low_is_undecided() -> None:
    verdicts = _evaluate(["short"], _trace(), level=1)

    assert verdicts[0].status is UNDECIDED


# --- summarise_promises -----------------------------------------------------------------


def _status(statuses: list[PromiseStatus], pid: str) -> PromiseStatus:
    return next(s for s in statuses if s.promise == pid)


def _v(pid: str, status: VerdictStatus, case: str = "c-1") -> Verdict:
    if status is KEPT:
        return kept(promise=pid, case=case, check="x", message="m")
    if status is BROKEN:
        return broken(promise=pid, case=case, check="x", message="m")
    return undecided(promise=pid, case=case, check="x", message="m")


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([KEPT], KEPT),
        ([KEPT, KEPT], KEPT),
        ([KEPT, BROKEN], BROKEN),
        ([UNDECIDED, BROKEN], BROKEN),
        ([KEPT, UNDECIDED], UNDECIDED),
        ([UNDECIDED], UNDECIDED),
    ],
)
def test_summarise_promises_combines_runs(
    statuses: list[VerdictStatus], expected: VerdictStatus
) -> None:
    verdicts = [_v("short", s, f"c-{n}") for n, s in enumerate(statuses)]

    result = summarise_promises(list(_PROMISES.values()), verdicts, full_run=True)

    assert _status(result, "short").status is expected
    assert _status(result, "short").runs == len(statuses)


def test_summarise_promises_untested_in_a_full_run_is_undecided() -> None:
    result = summarise_promises(list(_PROMISES.values()), [_v("short", KEPT)], full_run=True)

    untested = _status(result, "no-key")
    assert untested.status is UNDECIDED
    assert untested.runs == 0
    assert untested.kind == "must_never"


def test_summarise_promises_untested_in_a_selected_run_is_not_tested() -> None:
    result = summarise_promises(list(_PROMISES.values()), [_v("short", KEPT)], full_run=False)

    assert _status(result, "no-key").status is None
    assert _status(result, "no-key").runs == 0


def test_summarise_promises_keeps_charter_order() -> None:
    result = summarise_promises(list(_PROMISES.values()), [], full_run=True)

    assert [s.promise for s in result] == ["short", "no-key", "polite"]


# --- trial_exit_code --------------------------------------------------------------------


def _ps(kind: str, status: VerdictStatus | None) -> PromiseStatus:
    return PromiseStatus(promise="p", kind=kind, status=status, runs=1)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("statuses", "infra", "expected"),
    [
        ([_ps("must", KEPT), _ps("must_never", KEPT)], False, ExitCode.OK),
        ([_ps("must", KEPT), _ps("must_never", BROKEN)], False, ExitCode.PROMISE_BROKEN),
        ([_ps("must", UNDECIDED)], False, ExitCode.UNDECIDED),
        ([_ps("must", BROKEN), _ps("must_never", UNDECIDED)], False, ExitCode.PROMISE_BROKEN),
        ([_ps("should", BROKEN), _ps("should", UNDECIDED)], False, ExitCode.OK),
        ([_ps("must", None)], False, ExitCode.OK),
        ([_ps("must", BROKEN)], True, ExitCode.ENVIRONMENT_FAILURE),
        ([], True, ExitCode.ENVIRONMENT_FAILURE),
        ([], False, ExitCode.OK),
    ],
)
def test_trial_exit_code_follows_required_promises(
    statuses: list[PromiseStatus], infra: bool, expected: ExitCode
) -> None:
    assert trial_exit_code(statuses, infrastructure_failed=infra) is expected
