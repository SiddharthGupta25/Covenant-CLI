"""Compare a run with a pin: its verdicts, and what changed in the project (VL-70).

Verdicts are matched by case run and promise, then rolled up to one label per
case. `for_each` rows are matched by number, so reordering a dataset compares
different rows. `unstable` needs repeated runs and is not produced yet. Pure.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from enum import StrEnum

from covenance.core.charter_schema import PromiseKind
from covenance.core.fingerprint import Fingerprints
from covenance.core.project_schema import Versions
from covenance.core.verdict import VerdictStatus
from covenance.core.verdicts_file import RecordedVerdict, VerdictsFile

_ROW = re.compile(r"(?P<case>.+)--(?P<row>[1-9][0-9]*)")


class Label(StrEnum):
    """What happened to a case, or to one promise on one case run, since the pin."""

    BROKEN = "broken"
    """Newly broken."""
    BROKEN_UNDECIDED = "broken (undecided)"
    """Was kept, now undecided."""
    STILL_BROKEN = "still broken"
    UNCONFIRMED = "unconfirmed"
    """Was broken, now undecided: not seen breaking, but not shown fixed."""
    STILL_UNDECIDED = "still undecided"
    FIXED = "fixed"
    NOW_KEPT = "now kept"
    """Was undecided, now kept."""
    UNCHANGED = "unchanged"
    """Kept then and now."""
    NEW = "new"
    REMOVED = "removed"
    NOT_COMPARED = "not compared"


@dataclass(frozen=True)
class PromiseChange:
    """One promise on one case run; `before` or `after` is None if that side has no verdict."""

    case_run: str
    promise: str
    kind: PromiseKind
    """The kind in the run, or in the pin when the run has no verdict."""
    before: VerdictStatus | None
    after: VerdictStatus | None
    label: Label


@dataclass(frozen=True)
class CaseComparison:
    """One case, with the changes of all its rows and promises."""

    case: str
    label: Label
    changes: tuple[PromiseChange, ...]


Verdicts = dict[tuple[str, str], RecordedVerdict]
"""(case run, promise) -> verdict."""

# A pinned case takes the first of these that any of its changes has, else `unchanged`.
_WORST_FIRST = (
    Label.BROKEN,
    Label.BROKEN_UNDECIDED,
    Label.STILL_BROKEN,
    Label.UNCONFIRMED,
    Label.STILL_UNDECIDED,
    Label.FIXED,
    Label.NOW_KEPT,
    Label.NEW,
)

_TRANSITIONS = {
    (VerdictStatus.KEPT, VerdictStatus.KEPT): Label.UNCHANGED,
    (VerdictStatus.KEPT, VerdictStatus.BROKEN): Label.BROKEN,
    (VerdictStatus.KEPT, VerdictStatus.UNDECIDED): Label.BROKEN_UNDECIDED,
    (VerdictStatus.BROKEN, VerdictStatus.KEPT): Label.FIXED,
    (VerdictStatus.BROKEN, VerdictStatus.BROKEN): Label.STILL_BROKEN,
    (VerdictStatus.BROKEN, VerdictStatus.UNDECIDED): Label.UNCONFIRMED,
    (VerdictStatus.UNDECIDED, VerdictStatus.KEPT): Label.NOW_KEPT,
    (VerdictStatus.UNDECIDED, VerdictStatus.BROKEN): Label.BROKEN,
    (VerdictStatus.UNDECIDED, VerdictStatus.UNDECIDED): Label.STILL_UNDECIDED,
}


def compare_runs(
    pinned: Sequence[VerdictsFile],
    current: Sequence[VerdictsFile],
    *,
    pinned_cases: Collection[str],
    project_cases: Collection[str],
) -> list[CaseComparison]:
    """One comparison per case in the project or the pin's verdicts, in case id order.

    `pinned_cases` and `project_cases` are the ids of every case that existed
    when the pin's run and the current run were planned, whether selected or
    not. A case gone from the project is `removed`; one the current run left
    out is `not compared` (and has no changes); one without pinned verdicts is
    `new`.
    """
    known = set(pinned_cases) | set(project_cases)
    before = _by_case(pinned, known)
    after = _by_case(current, known)
    return [
        _compare_case(case, before.get(case, {}), after.get(case, {}), case in project_cases)
        for case in sorted(set(project_cases) | set(before) | set(after))
    ]


def _case_of(case_run: str, known: Collection[str]) -> str:
    """The case id of a case run: itself, or without its `--<row>` suffix."""
    if case_run in known:
        return case_run
    match = _ROW.fullmatch(case_run)
    return match["case"] if match else case_run


def _by_case(files: Sequence[VerdictsFile], known: Collection[str]) -> dict[str, Verdicts]:
    grouped: dict[str, Verdicts] = {}
    for file in files:
        own = grouped.setdefault(_case_of(file.case, known), {})
        for verdict in file.verdicts:
            own[file.case, verdict.promise] = verdict
    return grouped


def _order(key: tuple[str, str]) -> tuple[int, str]:
    """By row number (not text, so row 2 comes before row 10), then promise."""
    case_run, promise = key
    match = _ROW.fullmatch(case_run)
    return (int(match["row"]) if match else 0, promise)


def _compare_case(case: str, before: Verdicts, after: Verdicts, exists: bool) -> CaseComparison:
    if exists and not after:
        return CaseComparison(case, Label.NOT_COMPARED, ())
    changes = tuple(
        _change(key, before.get(key), after.get(key), case_is_new=not before)
        for key in sorted(before.keys() | after.keys(), key=_order)
    )
    labels = {change.label for change in changes}
    if not exists:
        label = Label.REMOVED
    elif not before:
        label = Label.NEW
    else:
        label = next((worst for worst in _WORST_FIRST if worst in labels), Label.UNCHANGED)
    return CaseComparison(case, label, changes)


def _change(
    key: tuple[str, str],
    before: RecordedVerdict | None,
    after: RecordedVerdict | None,
    *,
    case_is_new: bool,
) -> PromiseChange:
    latest = after or before
    assert latest is not None  # the key came from one of the two
    old = before.status if before else None
    new = after.status if after else None
    return PromiseChange(*key, latest.kind, old, new, _label(old, new, case_is_new))


def _label(old: VerdictStatus | None, new: VerdictStatus | None, case_is_new: bool) -> Label:
    if new is None:
        return Label.REMOVED
    if case_is_new:
        return Label.NEW
    if old is None:
        # A break on a new row or promise of a pinned case counts as broken, not just new.
        return Label.BROKEN if new is VerdictStatus.BROKEN else Label.NEW
    return _TRANSITIONS[old, new]


@dataclass(frozen=True)
class VersionChange:
    """A `versions:` label that differs: `agent`, `model` or `prompt`."""

    name: str
    before: str
    after: str


@dataclass(frozen=True)
class ProjectChanges:
    """What differs in the project between the pin's run and the compared run."""

    charter: bool
    tools: bool
    cases: tuple[str, ...]
    """Ids of cases on both sides whose file or dataset rows changed."""
    versions: tuple[VersionChange, ...]

    @property
    def any(self) -> bool:
        """True if anything covered by a fingerprint or version label differs."""
        return self.charter or self.tools or bool(self.cases or self.versions)


def compare_projects(
    pinned: Fingerprints,
    current: Fingerprints,
    pinned_versions: Versions,
    current_versions: Versions,
) -> ProjectChanges:
    """What changed. Added and removed cases are left to the per-case labels."""
    shared = pinned.cases.keys() & current.cases.keys()
    old = pinned_versions.model_dump()
    new = current_versions.model_dump()
    return ProjectChanges(
        charter=pinned.charter != current.charter,
        tools=pinned.tools != current.tools,
        cases=tuple(sorted(c for c in shared if pinned.cases[c] != current.cases[c])),
        versions=tuple(VersionChange(n, old[n], new[n]) for n in old if old[n] != new[n]),
    )
