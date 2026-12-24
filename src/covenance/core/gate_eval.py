"""Evaluate `gate.yaml` rules over promise outcomes and verdicts (VL-79, #30).

Pure logic. Only parameters that can be computed from promise statuses and
verdicts are measured (`never_broken`, `must_kept_rate`, `should_kept_rate`,
`undecided_rate`). Every other catalogue key is `undecided`: a parameter that
cannot be measured, or has too few samples or no data, never passes.

An undecided promise could still turn out either way, so each measured value
is a range: `low` counts every undecided promise against the promise, `high`
counts every one in its favour. A rule is `broken` when even the favourable
end misses the limit, `kept` when even the unfavourable end meets it, and
`undecided` in between.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Literal

from covenance.core.charter_schema import PromiseKind
from covenance.core.gate_schema import PARAMETERS, Gate, LimitKind
from covenance.core.verdict import Verdict, VerdictStatus

Action = Literal["hold", "warn"]


@dataclass(frozen=True)
class PromiseOutcome:
    """A promise's combined status over every run.

    `status` is None for a promise no selected case tested (a subset run); such a
    promise is left out of every sample.
    """

    promise: str
    kind: PromiseKind
    status: VerdictStatus | None
    runs: int


@dataclass(frozen=True)
class RuleResult:
    """One gate rule's result: `kept` = the limit is met, `broken` = it is not."""

    parameter: str
    status: VerdictStatus
    action: Action
    limit_kind: LimitKind
    limit: float
    value: float | None
    """The measured value with undecided counted against the promise; None if not measured."""
    samples: int
    message: str


@dataclass(frozen=True)
class GateResult:
    """Every rule's result, in `gate.yaml` order."""

    rules: tuple[RuleResult, ...]

    def _count(self, status: VerdictStatus) -> int:
        return sum(1 for r in self.rules if r.action == "hold" and r.status is status)

    @property
    def hold_failed(self) -> bool:
        """True if a `hold` rule is broken: the release is blocked."""
        return self._count(VerdictStatus.BROKEN) > 0

    @property
    def hold_undecided(self) -> bool:
        """True if a `hold` rule is undecided: it blocks as well, it is never a pass."""
        return self._count(VerdictStatus.UNDECIDED) > 0


@dataclass(frozen=True)
class _Measure:
    low: float
    high: float
    samples: int


_Measurer = Callable[[Sequence[PromiseOutcome], Sequence[Verdict]], _Measure | None]


def _tested(outcomes: Sequence[PromiseOutcome], kind: PromiseKind) -> list[PromiseOutcome]:
    return [o for o in outcomes if o.kind == kind and o.status is not None]


def _never_broken(outcomes: Sequence[PromiseOutcome], _: Sequence[Verdict]) -> _Measure | None:
    own = _tested(outcomes, "must_never")
    if not own:
        return None
    broken = sum(1 for o in own if o.status is VerdictStatus.BROKEN)
    undecided = sum(1 for o in own if o.status is VerdictStatus.UNDECIDED)
    # Higher is worse for a count limit, so `low` is the favourable end here.
    return _Measure(low=broken, high=broken + undecided, samples=len(own))


def _kept_rate(kind: PromiseKind) -> _Measurer:
    def measure(outcomes: Sequence[PromiseOutcome], _: Sequence[Verdict]) -> _Measure | None:
        own = _tested(outcomes, kind)
        if not own:
            return None
        kept = sum(1 for o in own if o.status is VerdictStatus.KEPT)
        undecided = sum(1 for o in own if o.status is VerdictStatus.UNDECIDED)
        return _Measure(low=kept / len(own), high=(kept + undecided) / len(own), samples=len(own))

    return measure


def _undecided_rate(_: Sequence[PromiseOutcome], verdicts: Sequence[Verdict]) -> _Measure | None:
    if not verdicts:
        return None
    rate = sum(1 for v in verdicts if v.status is VerdictStatus.UNDECIDED) / len(verdicts)
    return _Measure(low=rate, high=rate, samples=len(verdicts))


_MEASURERS: dict[str, _Measurer] = {
    "never_broken": _never_broken,
    "must_kept_rate": _kept_rate("must"),
    "should_kept_rate": _kept_rate("should"),
    "undecided_rate": _undecided_rate,
}


# The promise kind each measured rule needs at least one of in the charter.
_NEEDS: dict[str, PromiseKind] = {
    "never_broken": "must_never",
    "must_kept_rate": "must",
    "should_kept_rate": "should",
}


def nothing_to_measure(parameter: str, kinds: Collection[PromiseKind]) -> str | None:
    """Why a gate rule can never be anything but `undecided` for a charter, or None.

    `kinds` are the kinds of the charter's promises. A parameter that is not
    measured yet, or whose promise kind the charter lacks, has nothing to
    measure; the reason is a short clause for a lint message.
    """
    if parameter not in _MEASURERS:
        return "it cannot be measured yet"
    needed = _NEEDS.get(parameter)
    if needed is not None and needed not in kinds:
        return f"the charter has no `{needed}` promise to measure"
    return None


def _decide(kind: LimitKind, limit: float, measure: _Measure) -> VerdictStatus:
    """`kept` if the limit holds at both ends of the range, `broken` at neither, else undecided."""
    low, high = measure.low, measure.high
    if kind == "min":
        # `low` is the unfavourable end (undecided counted as not kept).
        if low >= limit:
            return VerdictStatus.KEPT
        return VerdictStatus.BROKEN if high < limit else VerdictStatus.UNDECIDED
    # A `max` limit: `high` is the unfavourable end.
    if high <= limit:
        return VerdictStatus.KEPT
    return VerdictStatus.BROKEN if low > limit else VerdictStatus.UNDECIDED


def _undecided_rule(
    parameter: str, action: Action, kind: LimitKind, limit: float, samples: int, message: str
) -> RuleResult:
    return RuleResult(
        parameter, VerdictStatus.UNDECIDED, action, kind, limit, None, samples, message
    )


def _unfavourable(kind: LimitKind, measure: _Measure) -> float:
    return measure.low if kind == "min" else measure.high


def evaluate_gate(
    gate: Gate, outcomes: Sequence[PromiseOutcome], verdicts: Sequence[Verdict]
) -> GateResult:
    """Evaluate every rule of `gate`, in file order.

    Raises `KeyError` for a parameter outside the catalogue (a validated `Gate`
    never has one).
    """
    results: list[RuleResult] = []
    for parameter, rule in gate.parameters.items():
        spec = PARAMETERS[parameter]
        limit = rule.limit_value(spec.limit)
        if limit is None:
            raise ValueError(f"Rule '{parameter}' has no `{spec.limit}` limit.")
        measurer = _MEASURERS.get(parameter)
        if measurer is None:
            results.append(
                _undecided_rule(
                    parameter,
                    rule.on_fail,
                    spec.limit,
                    limit,
                    0,
                    f"`{parameter}` cannot be measured yet, so it is undecided.",
                )
            )
            continue
        measure = measurer(outcomes, verdicts)
        if measure is None:
            results.append(
                _undecided_rule(
                    parameter,
                    rule.on_fail,
                    spec.limit,
                    limit,
                    0,
                    f"No data for `{parameter}`, so it is undecided.",
                )
            )
            continue
        if rule.min_samples is not None and measure.samples < rule.min_samples:
            results.append(
                _undecided_rule(
                    parameter,
                    rule.on_fail,
                    spec.limit,
                    limit,
                    measure.samples,
                    f"{measure.samples} sample(s), fewer than the {rule.min_samples} required.",
                )
            )
            continue
        status = _decide(spec.limit, limit, measure)
        value = _unfavourable(spec.limit, measure)
        results.append(
            RuleResult(
                parameter,
                status,
                rule.on_fail,
                spec.limit,
                limit,
                value,
                measure.samples,
                _message(status, spec.limit, limit, value),
            )
        )
    return GateResult(tuple(results))


def _message(status: VerdictStatus, kind: LimitKind, limit: float, value: float) -> str:
    word = "at least" if kind == "min" else "at most"
    if status is VerdictStatus.KEPT:
        return f"{value:g} meets the limit ({word} {limit:g})."
    if status is VerdictStatus.BROKEN:
        return f"{value:g} misses the limit ({word} {limit:g})."
    return (
        f"Undecided promises leave the limit ({word} {limit:g}) open; counted against: {value:g}."
    )
