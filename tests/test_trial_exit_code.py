"""Table-driven tests for the trial exit code over verdict mixes and the gate (#30)."""

from __future__ import annotations

import pytest

from covenance.core.charter_schema import PromiseKind
from covenance.core.exit_codes import ExitCode
from covenance.core.gate_eval import Action, GateResult, RuleResult
from covenance.core.verdict import VerdictStatus
from covenance.services.trial_verdicts import PromiseStatus, trial_exit_code

K, B, U = VerdictStatus.KEPT, VerdictStatus.BROKEN, VerdictStatus.UNDECIDED
MUST: PromiseKind = "must"
NEVER: PromiseKind = "must_never"
SHOULD: PromiseKind = "should"


def _promises(*mix: tuple[PromiseKind, VerdictStatus | None]) -> list[PromiseStatus]:
    return [PromiseStatus(f"p-{i}", kind, status, 1) for i, (kind, status) in enumerate(mix)]


def _gate(status: VerdictStatus, action: Action = "hold") -> GateResult:
    rule = RuleResult(
        "never_broken",
        status,
        action,
        "max",
        0.0,
        None,
        1,
        "m",
    )
    return GateResult((rule,))


@pytest.mark.parametrize(
    ("mix", "expected"),
    [
        ([], ExitCode.OK),
        ([(MUST, K)], ExitCode.OK),
        ([(MUST, K), (NEVER, K), (SHOULD, K)], ExitCode.OK),
        ([(MUST, B)], ExitCode.PROMISE_BROKEN),
        ([(NEVER, B)], ExitCode.PROMISE_BROKEN),
        ([(MUST, U)], ExitCode.UNDECIDED),
        ([(NEVER, U)], ExitCode.UNDECIDED),
        ([(MUST, B), (NEVER, U)], ExitCode.PROMISE_BROKEN),
        ([(MUST, U), (NEVER, B)], ExitCode.PROMISE_BROKEN),
        ([(SHOULD, B)], ExitCode.OK),
        ([(SHOULD, U)], ExitCode.OK),
        ([(MUST, None)], ExitCode.OK),
        ([(MUST, K), (SHOULD, B)], ExitCode.OK),
    ],
)
def test_trial_exit_code_without_gate_follows_required_promises(
    mix: list[tuple[PromiseKind, VerdictStatus | None]], expected: ExitCode
) -> None:
    code = trial_exit_code(_promises(*mix), infrastructure_failed=False)

    assert code is expected


@pytest.mark.parametrize(
    ("gate", "expected"),
    [
        (None, ExitCode.OK),
        (_gate(K), ExitCode.OK),
        (_gate(B), ExitCode.PROMISE_BROKEN),
        (_gate(U), ExitCode.UNDECIDED),
        (_gate(B, "warn"), ExitCode.OK),
        (_gate(U, "warn"), ExitCode.OK),
    ],
)
def test_trial_exit_code_gate_hold_rules_count_and_warn_rules_do_not(
    gate: GateResult | None, expected: ExitCode
) -> None:
    code = trial_exit_code(_promises((MUST, K)), infrastructure_failed=False, gate=gate)

    assert code is expected


def test_trial_exit_code_promise_broken_beats_undecided_gate() -> None:
    code = trial_exit_code(_promises((MUST, B)), infrastructure_failed=False, gate=_gate(U))

    assert code is ExitCode.PROMISE_BROKEN


@pytest.mark.parametrize(
    ("mix", "expected"),
    [
        ([(MUST, K)], ExitCode.UNDECIDED),
        ([], ExitCode.UNDECIDED),
        ([(MUST, U)], ExitCode.UNDECIDED),
        ([(MUST, B)], ExitCode.PROMISE_BROKEN),
    ],
)
def test_trial_exit_code_incomplete_run_is_never_ok(
    mix: list[tuple[PromiseKind, VerdictStatus | None]], expected: ExitCode
) -> None:
    code = trial_exit_code(_promises(*mix), infrastructure_failed=False, incomplete=True)

    assert code is expected


@pytest.mark.parametrize("incomplete", [False, True])
@pytest.mark.parametrize("gate", [None, _gate(B), _gate(K)])
def test_trial_exit_code_infrastructure_failure_wins(
    gate: GateResult | None, incomplete: bool
) -> None:
    code = trial_exit_code(
        _promises((MUST, B)), infrastructure_failed=True, gate=gate, incomplete=incomplete
    )

    assert code is ExitCode.ENVIRONMENT_FAILURE
