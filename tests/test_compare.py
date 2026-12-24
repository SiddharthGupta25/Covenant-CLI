"""Comparing a run with a pin, per case run and promise, then per case (VL-70)."""

from __future__ import annotations

import pytest

from covenance.core.charter_schema import PromiseKind
from covenance.core.compare import (
    CaseComparison,
    Label,
    ProjectChanges,
    VersionChange,
    compare_projects,
    compare_runs,
)
from covenance.core.fingerprint import Fingerprints
from covenance.core.project_schema import Versions
from covenance.core.verdict import VerdictStatus
from covenance.core.verdicts_file import RecordedVerdict, VerdictsFile

KEPT = VerdictStatus.KEPT
BROKEN = VerdictStatus.BROKEN
UNDECIDED = VerdictStatus.UNDECIDED


def _run(case_run: str, kind: PromiseKind = "must", **promises: VerdictStatus) -> VerdictsFile:
    verdicts = [
        RecordedVerdict(
            promise=promise, case=case_run, status=status, check="c", message="m", kind=kind
        )
        for promise, status in promises.items()
    ]
    return VerdictsFile(run_id="r", case=case_run, connection_level=1, verdicts=verdicts)


def _compare(
    before: list[VerdictsFile],
    after: list[VerdictsFile],
    project: tuple[str, ...] = ("a",),
    pinned: tuple[str, ...] = ("a",),
) -> list[CaseComparison]:
    return compare_runs(before, after, pinned_cases=pinned, project_cases=project)


@pytest.mark.parametrize(
    ("before", "after", "label"),
    [
        (KEPT, KEPT, Label.UNCHANGED),
        (KEPT, BROKEN, Label.BROKEN),
        (KEPT, UNDECIDED, Label.BROKEN_UNDECIDED),
        (BROKEN, KEPT, Label.FIXED),
        (BROKEN, BROKEN, Label.STILL_BROKEN),
        (BROKEN, UNDECIDED, Label.UNCONFIRMED),
        (UNDECIDED, KEPT, Label.NOW_KEPT),
        (UNDECIDED, BROKEN, Label.BROKEN),
        (UNDECIDED, UNDECIDED, Label.STILL_UNDECIDED),
    ],
)
def test_compare_runs_status_transition_gets_label(
    before: VerdictStatus, after: VerdictStatus, label: Label
) -> None:
    [case] = _compare([_run("a", p=before)], [_run("a", p=after)])

    [change] = case.changes
    assert (case.label, change.label) == (label, label)
    assert (change.before, change.after) == (before, after)


def test_compare_runs_broken_and_fixed_promises_labels_case_broken() -> None:
    [case] = _compare([_run("a", p=BROKEN, q=KEPT)], [_run("a", p=KEPT, q=BROKEN)])

    assert case.label is Label.BROKEN
    assert [c.label for c in case.changes] == [Label.FIXED, Label.BROKEN]


def test_compare_runs_case_only_in_run_is_new_even_if_broken() -> None:
    [case] = _compare([], [_run("a", p=BROKEN)], pinned=())

    assert case.label is Label.NEW
    assert [(c.label, c.before, c.after) for c in case.changes] == [(Label.NEW, None, BROKEN)]


def test_compare_runs_case_gone_from_project_is_removed() -> None:
    [case] = _compare([_run("a", p=KEPT)], [], project=())

    assert case.label is Label.REMOVED
    assert [(c.label, c.before, c.after) for c in case.changes] == [(Label.REMOVED, KEPT, None)]


@pytest.mark.parametrize("before", [[_run("a", p=KEPT)], []])
def test_compare_runs_case_left_out_of_run_is_not_compared(before: list[VerdictsFile]) -> None:
    [case] = _compare(before, [])

    assert (case.case, case.label, case.changes) == ("a", Label.NOT_COMPARED, ())


@pytest.mark.parametrize(
    ("status", "case_label", "change_label"),
    [(BROKEN, Label.BROKEN, Label.BROKEN), (UNDECIDED, Label.NEW, Label.NEW)],
)
def test_compare_runs_promise_added_to_pinned_case(
    status: VerdictStatus, case_label: Label, change_label: Label
) -> None:
    [case] = _compare([_run("a", p=KEPT)], [_run("a", p=KEPT, q=status)])

    assert case.label is case_label
    assert case.changes[1].label is change_label


def test_compare_runs_promise_dropped_from_case_is_removed_change() -> None:
    [case] = _compare([_run("a", p=KEPT, q=BROKEN)], [_run("a", p=KEPT)])

    assert case.label is Label.UNCHANGED
    assert [c.label for c in case.changes] == [Label.UNCHANGED, Label.REMOVED]


def test_compare_runs_dataset_rows_roll_up_to_one_case_in_row_order() -> None:
    before = [_run("a--2", p=KEPT), _run("a--10", p=KEPT)]
    after = [_run("a--10", p=BROKEN), _run("a--2", p=KEPT)]

    [case] = _compare(before, after)

    assert (case.case, case.label) == ("a", Label.BROKEN)
    assert [c.case_run for c in case.changes] == ["a--2", "a--10"]


def test_compare_runs_case_id_that_looks_like_a_row_is_its_own_case() -> None:
    ids = ("a", "a--1")

    cases = _compare([_run("a--1", p=KEPT)], [_run("a--1", p=KEPT)], project=ids, pinned=ids)

    assert [(c.case, c.label) for c in cases] == [
        ("a", Label.NOT_COMPARED),
        ("a--1", Label.UNCHANGED),
    ]


def test_compare_runs_change_carries_the_current_promise_kind() -> None:
    [case] = _compare([_run("a", "must", p=KEPT)], [_run("a", "should", p=BROKEN)])

    assert case.changes[0].kind == "should"


def test_compare_runs_nothing_at_all_is_empty() -> None:
    assert _compare([], [], project=(), pinned=()) == []


@pytest.mark.parametrize(
    ("worse", "better"),
    [
        ((KEPT, BROKEN), (KEPT, UNDECIDED)),
        ((KEPT, UNDECIDED), (BROKEN, BROKEN)),
        ((BROKEN, BROKEN), (BROKEN, UNDECIDED)),
        ((BROKEN, UNDECIDED), (UNDECIDED, UNDECIDED)),
        ((UNDECIDED, UNDECIDED), (BROKEN, KEPT)),
        ((BROKEN, KEPT), (UNDECIDED, KEPT)),
        ((UNDECIDED, KEPT), (KEPT, KEPT)),
    ],
)
def test_compare_runs_mixed_case_takes_the_worst_label(
    worse: tuple[VerdictStatus, VerdictStatus], better: tuple[VerdictStatus, VerdictStatus]
) -> None:
    [case] = _compare([_run("a", p=better[0], q=worse[0])], [_run("a", p=better[1], q=worse[1])])

    assert case.label is case.changes[1].label


def test_compare_projects_reports_each_difference_and_ignores_added_cases() -> None:
    before = Fingerprints(charter="c1", cases={"a": "1", "b": "1", "gone": "1"}, tools="t1")
    after = Fingerprints(charter="c1", cases={"a": "1", "b": "2", "added": "1"}, tools="t2")

    changes = compare_projects(before, after, Versions(prompt="p1"), Versions(prompt="p2"))

    assert changes == ProjectChanges(
        charter=False,
        tools=True,
        cases=("b",),
        versions=(VersionChange("prompt", "p1", "p2"),),
    )
    assert changes.any


def test_compare_projects_identical_inputs_report_nothing() -> None:
    same = Fingerprints(charter="c", cases={"a": "1"}, tools="t")

    assert not compare_projects(same, same, Versions(), Versions()).any
