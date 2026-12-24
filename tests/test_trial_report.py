"""The ordered report model: sections, totals, infrastructure vs agent failures (#30)."""

from __future__ import annotations

import pytest

from covenance.core.charter_schema import PromiseKind
from covenance.core.exit_codes import ExitCode
from covenance.core.trace import Usage
from covenance.core.verdict import Verdict, VerdictStatus
from covenance.services.trial import AGENT_ERROR, COMPLETED, FAILED, CaseSummary, TrialSummary
from covenance.services.trial_report import build_report, totals_lines
from covenance.services.trial_verdicts import PromiseStatus

K, B, U = VerdictStatus.KEPT, VerdictStatus.BROKEN, VerdictStatus.UNDECIDED


def _verdict(case: str, promise: str, status: VerdictStatus, step: int | None = None) -> Verdict:
    return Verdict(
        promise=promise,
        case=case,
        status=status,
        check="equals",
        step=None if status is U else step,
        message=f"{promise} {status.value}",
    )


def _case(
    name: str,
    status: str = COMPLETED,
    verdicts: tuple[Verdict, ...] = (),
    usage: Usage | None = None,
) -> CaseSummary:
    return CaseSummary(
        name, status, "", f"{name}.yaml", f"{name}.verdicts.yaml", 3, verdicts, usage or Usage()
    )


def _summary(
    cases: tuple[CaseSummary, ...],
    kinds: dict[str, PromiseKind] | None = None,
    *,
    incomplete: bool = False,
    planned: int | None = None,
) -> TrialSummary:
    kinds = kinds or {"a-must": "must", "b-never": "must_never", "c-should": "should"}
    return TrialSummary(
        run_id="20261220T100000Z",
        directory=".covenance/runs/20261220T100000Z",
        cases=cases,
        live_cases=(),
        aborted=None,
        exit_code=ExitCode.PROMISE_BROKEN,
        promises=tuple(PromiseStatus(p, k, None, 1) for p, k in kinds.items()),
        incomplete=incomplete,
        runs_planned=len(cases) if planned is None else planned,
    )


def test_build_report_lists_only_broken_and_undecided_verdicts_in_their_sections() -> None:
    case = _case(
        "one",
        verdicts=(
            _verdict("one", "a-must", K),
            _verdict("one", "b-never", B, 4),
            _verdict("one", "c-should", U),
        ),
    )

    report = build_report(_summary((case,)))

    assert [(e.promise, e.step) for e in report.broken] == [("b-never", 4)]
    assert [e.promise for e in report.undecided] == ["c-should"]


def test_build_report_orders_by_kind_then_run_order() -> None:
    first = _case(
        "first", verdicts=(_verdict("first", "c-should", B), _verdict("first", "a-must", B))
    )
    second = _case(
        "second", verdicts=(_verdict("second", "b-never", B), _verdict("second", "a-must", B))
    )

    report = build_report(_summary((first, second)))

    assert [(e.case, e.promise) for e in report.broken] == [
        ("second", "b-never"),
        ("first", "a-must"),
        ("second", "a-must"),
        ("first", "c-should"),
    ]


def test_build_report_totals_count_infrastructure_failures_apart_from_agent_errors() -> None:
    cases = (
        _case("ok"),
        _case("raised", AGENT_ERROR),
        _case("raised-too", AGENT_ERROR),
        _case("stuck", FAILED),
    )

    totals = build_report(_summary(cases)).totals

    assert (totals.completed, totals.agent_errors, totals.infrastructure_failures) == (1, 2, 1)
    assert totals.runs_done == 4


def test_build_report_totals_count_verdicts_and_sum_cost() -> None:
    one = _case(
        "one",
        verdicts=(_verdict("one", "a-must", K), _verdict("one", "b-never", B, 2)),
        usage=Usage(input_tokens=10, output_tokens=5, seconds=1.5),
    )
    two = _case(
        "two",
        verdicts=(_verdict("two", "a-must", U),),
        usage=Usage(input_tokens=7, output_tokens=3, seconds=0.5),
    )

    totals = build_report(_summary((one, two))).totals

    assert (totals.kept, totals.broken, totals.undecided) == (1, 1, 1)
    assert (totals.input_tokens, totals.output_tokens, totals.seconds) == (17, 8, 2.0)
    assert totals.unmetered_calls == 0


def test_build_report_empty_summary_has_empty_sections_and_zero_totals() -> None:
    report = build_report(_summary((), planned=0))

    assert report.broken == () and report.undecided == ()
    assert report.totals.runs_done == 0 and report.totals.seconds == 0.0


def test_build_report_incomplete_run_shows_planned_and_done() -> None:
    report = build_report(_summary((_case("one"),), incomplete=True, planned=3))

    assert report.incomplete
    data = report.to_data()
    assert data["incomplete"] is True
    assert data["totals"]["runs_planned"] == 3  # type: ignore[index]
    assert data["totals"]["runs_done"] == 1  # type: ignore[index]


def test_report_to_data_key_order_is_fixed() -> None:
    data = build_report(_summary((_case("one"),))).to_data()

    assert list(data) == ["run_id", "incomplete", "exit_code", "broken", "undecided", "totals"]
    assert list(data["totals"]) == [  # type: ignore[call-overload]
        "runs_planned",
        "runs_done",
        "completed",
        "agent_errors",
        "infrastructure_failures",
        "verdicts",
        "cost",
    ]


@pytest.mark.parametrize(
    "unmetered, suffix",
    [(0, ""), (3, ", 3 model call(s) with no usage")],
)
def test_totals_lines_name_unmetered_calls_only_when_there_are_any(
    unmetered: int, suffix: str
) -> None:
    usage = Usage(input_tokens=1, unmetered_calls=unmetered)
    report = build_report(_summary((_case("one", verdicts=(), usage=usage),)))

    cost = totals_lines(report.totals)["cost"]

    assert cost == f"1 input tokens, 0 output tokens, 0.0 s{suffix}"
    assert report.to_data()["totals"]["cost"]["unmetered_calls"] == unmetered  # type: ignore[index]
