"""Tests for the check registry and the evaluation rules shared by every check (VL-16, VL-69)."""

from __future__ import annotations

import pytest

from covenance.core.charter_schema import Promise
from covenance.core.checks import (
    Check,
    CheckContext,
    CheckParams,
    CheckRegistry,
    Outcome,
    evaluate_promise,
)
from covenance.core.trace import MessageStep, Trace
from covenance.core.verdict import Verdict, VerdictStatus


class _Params(CheckParams):
    limit: int


def _promise(check: dict[str, object]) -> Promise:
    return Promise.model_validate({"id": "p-1", "kind": "must", "text": "t", "check": check})


def _trace() -> Trace:
    return Trace(steps=[MessageStep(step=1, role="user", content="hi")])


def _make(
    evaluate: object = None, *, min_level: int = 1, calls: list[int] | None = None
) -> Check[_Params]:
    def default(ctx: CheckContext, params: _Params) -> Outcome:
        if calls is not None:
            calls.append(params.limit)
        return Outcome.kept("fine", step=1)

    fn = evaluate if callable(evaluate) else default
    return Check(name="demo", params_model=_Params, evaluate=fn, min_level=min_level)


def _registry(check: Check[_Params]) -> CheckRegistry:
    registry = CheckRegistry()
    registry.register(check)
    return registry


def _run(
    registry: CheckRegistry,
    check: dict[str, object] | None = None,
    *,
    trace: Trace | None = None,
    level: int = 3,
) -> Verdict:
    return evaluate_promise(
        _promise(check or {"type": "demo", "limit": 2}),
        case="c-1",
        trace=_trace() if trace is None else trace,
        level=level,
        registry=registry,
    )


def test_registry_get_returns_registered_check() -> None:
    check = _make()
    registry = _registry(check)

    assert registry.get("demo") is check
    assert registry.names() == ["demo"]


def test_registry_get_unknown_name_returns_none() -> None:
    assert CheckRegistry().get("nope") is None


def test_registry_duplicate_name_is_rejected() -> None:
    registry = _registry(_make())

    with pytest.raises(ValueError, match="demo"):
        registry.register(_make())


@pytest.mark.parametrize("level", [0, 4])
def test_check_min_level_outside_1_to_3_is_rejected(level: int) -> None:
    with pytest.raises(ValueError, match="level"):
        _make(min_level=level)


def test_evaluate_kept_records_check_inputs_and_step() -> None:
    verdict = _run(_registry(_make()))

    assert verdict.status is VerdictStatus.KEPT
    assert verdict.promise == "p-1"
    assert verdict.case == "c-1"
    assert verdict.check == "demo"
    assert verdict.inputs == {"limit": 2}
    assert verdict.step == 1
    assert verdict.message == "fine"


def test_evaluate_broken_outcome_becomes_broken_verdict() -> None:
    check = _make(lambda ctx, params: Outcome.broken("too many", step=1))

    verdict = _run(_registry(check))

    assert verdict.status is VerdictStatus.BROKEN
    assert verdict.step == 1


def test_evaluate_unknown_check_type_is_undecided_and_names_the_type() -> None:
    verdict = _run(CheckRegistry(), {"type": "mystery"})

    assert verdict.status is VerdictStatus.UNDECIDED
    assert verdict.check == "mystery"
    assert "mystery" in verdict.message


@pytest.mark.parametrize(
    "spec",
    [{"type": "demo"}, {"type": "demo", "limit": "x"}, {"type": "demo", "limit": 1, "typo": 1}],
)
def test_evaluate_bad_params_is_undecided_and_does_not_run_the_check(
    spec: dict[str, object],
) -> None:
    calls: list[int] = []

    verdict = _run(_registry(_make(calls=calls)), spec)

    assert verdict.status is VerdictStatus.UNDECIDED
    assert "parameters" in verdict.message
    assert verdict.inputs == {k: v for k, v in spec.items() if k != "type"}
    assert calls == []


@pytest.mark.parametrize(
    ("level", "expected"),
    [(1, VerdictStatus.UNDECIDED), (2, VerdictStatus.KEPT), (3, VerdictStatus.KEPT)],
)
def test_evaluate_level_below_minimum_is_undecided_boundary_runs(
    level: int, expected: VerdictStatus
) -> None:
    calls: list[int] = []
    registry = _registry(_make(min_level=2, calls=calls))

    verdict = _run(registry, level=level)

    assert verdict.status is expected
    assert len(calls) == (0 if expected is VerdictStatus.UNDECIDED else 1)
    if expected is VerdictStatus.UNDECIDED:
        assert "level 2" in verdict.message
        assert "level 1" in verdict.message


def test_evaluate_empty_trace_is_undecided_and_does_not_run_the_check() -> None:
    calls: list[int] = []

    verdict = _run(_registry(_make(calls=calls)), trace=Trace())

    assert verdict.status is VerdictStatus.UNDECIDED
    assert "no evidence" in verdict.message.lower()
    assert calls == []


def test_evaluate_check_that_raises_is_undecided_with_the_error() -> None:
    def boom(ctx: CheckContext, params: _Params) -> Outcome:
        raise RuntimeError("kaput")

    verdict = _run(_registry(_make(boom)))

    assert verdict.status is VerdictStatus.UNDECIDED
    assert "kaput" in verdict.message
    assert verdict.step is None


def test_evaluate_undecided_outcome_is_passed_through() -> None:
    check = _make(lambda ctx, params: Outcome.undecided("cannot tell"))

    verdict = _run(_registry(check))

    assert verdict.status is VerdictStatus.UNDECIDED
    assert verdict.message == "cannot tell"
