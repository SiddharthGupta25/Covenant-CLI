"""Evaluate a run's promises, combine them across runs and decide the exit code (#29).

Pure logic over traces and verdicts; storing and printing live elsewhere.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from covenance.core.charter_schema import Promise, PromiseKind
from covenance.core.checks import CheckRegistry, evaluate_promise
from covenance.core.exit_codes import ExitCode
from covenance.core.gate_eval import GateResult
from covenance.core.trace import Trace
from covenance.core.verdict import Verdict, VerdictStatus, undecided

REQUIRED_KINDS: frozenset[PromiseKind] = frozenset({"must", "must_never"})


@dataclass(frozen=True)
class PromiseStatus:
    """A promise's standing after every run: its combined status and how many runs tested it.

    `status` is None only for a promise no selected case tests in a run that
    selected a subset of cases ("not tested"); in a full run it is `undecided`.
    """

    promise: str
    kind: PromiseKind
    status: VerdictStatus | None
    runs: int


def evaluate_run(
    *,
    promises: Mapping[str, Promise],
    tests: Sequence[str],
    case: str,
    trace: Trace,
    level: int,
    finished: bool,
    registry: CheckRegistry,
) -> list[Verdict]:
    """One verdict per promise in `tests`, in that order.

    If the run did not `finish` (an infrastructure failure cut it short), the
    partial trace is still evaluated: a break already seen is real evidence and
    stays `broken`, but a `kept` becomes `undecided`, because an incomplete run
    cannot show a promise was kept. Raises `ValueError` for a promise not in
    `promises` (callers check that before running).
    """
    verdicts: list[Verdict] = []
    for promise_id in tests:
        promise = promises.get(promise_id)
        if promise is None:
            raise ValueError(f"Case '{case}' tests unknown promise '{promise_id}'.")
        verdict = evaluate_promise(promise, case=case, trace=trace, level=level, registry=registry)
        if not finished and verdict.status is VerdictStatus.KEPT:
            verdict = undecided(
                promise=verdict.promise,
                case=verdict.case,
                check=verdict.check,
                inputs=verdict.inputs,
                message=f"The run did not finish, so this cannot be confirmed ({verdict.message})",
            )
        verdicts.append(verdict)
    return verdicts


def _combine(statuses: Iterable[VerdictStatus]) -> VerdictStatus:
    found = set(statuses)
    if VerdictStatus.BROKEN in found:
        return VerdictStatus.BROKEN
    if VerdictStatus.UNDECIDED in found or not found:
        return VerdictStatus.UNDECIDED
    return VerdictStatus.KEPT


def summarise_promises(
    promises: Sequence[Promise], verdicts: Sequence[Verdict], *, full_run: bool
) -> list[PromiseStatus]:
    """Combine verdicts per promise, in charter order.

    Any broken run makes the promise broken, else any undecided run makes it
    undecided, else kept. A promise with no verdict is `undecided` in a full run
    (nothing proves it) and None ("not tested") when only some cases were selected.
    """
    result: list[PromiseStatus] = []
    for promise in promises:
        own = [v for v in verdicts if v.promise == promise.id]
        if own:
            status: VerdictStatus | None = _combine(v.status for v in own)
        else:
            status = VerdictStatus.UNDECIDED if full_run else None
        result.append(PromiseStatus(promise.id, promise.kind, status, len(own)))
    return result


def trial_exit_code(
    statuses: Iterable[PromiseStatus],
    *,
    infrastructure_failed: bool,
    gate: GateResult | None = None,
    incomplete: bool = False,
) -> ExitCode:
    """4 if a run could not finish, else 1 if something is broken, 2 if something is undecided.

    Broken means a required promise is broken or a `hold` gate rule failed;
    undecided means a required promise or a `hold` rule is undecided, or the run
    was interrupted (`incomplete`: cases that never ran prove nothing, so it is
    never 0). Only `must` and `must_never` promises count; `should` promises and
    `warn` rules are reported but never change the exit code. Without a `gate`
    only the promises count.
    """
    if infrastructure_failed:
        return ExitCode.ENVIRONMENT_FAILURE
    required = [s.status for s in statuses if s.kind in REQUIRED_KINDS]
    if VerdictStatus.BROKEN in required or (gate is not None and gate.hold_failed):
        return ExitCode.PROMISE_BROKEN
    if (
        VerdictStatus.UNDECIDED in required
        or incomplete
        or (gate is not None and gate.hold_undecided)
    ):
        return ExitCode.UNDECIDED
    return ExitCode.OK
