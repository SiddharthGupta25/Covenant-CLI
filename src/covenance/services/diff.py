"""Compare a stored trial run with a pin (VL-51, VL-70). Reads stored files only."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from covenance.core.compare import (
    CaseComparison,
    Label,
    ProjectChanges,
    compare_projects,
    compare_runs,
)
from covenance.core.exit_codes import ExitCode
from covenance.core.pin import Pin
from covenance.core.verdict import VerdictStatus
from covenance.services.pin_store import load_pin, pin_dir
from covenance.services.stored_run import load_case_run, load_complete_run
from covenance.services.trial_verdicts import REQUIRED_KINDS


@dataclass(frozen=True)
class DiffReport:
    """A run set against a pin."""

    pin: Pin
    run_id: str
    cases: list[CaseComparison]
    """In case id order."""
    changes: ProjectChanges

    @property
    def exit_code(self) -> ExitCode:
        """1 if a required promise is newly broken, 2 if one went from kept to undecided.

        A break in a case the pin does not have is new too. A promise that was
        already broken stays 0 here; `vow trial run` reports it.
        """
        return min(
            (_severity(case) for case in self.cases), default=ExitCode.OK, key=_RANK.__getitem__
        )

    def worst_first(self) -> list[CaseComparison]:
        """The cases that set the exit code first, then by label."""
        order = list(_DISPLAY_ORDER)
        return sorted(
            self.cases,
            key=lambda c: (_RANK[_severity(c)], order.index(c.label), c.case),
        )


_RANK = {ExitCode.PROMISE_BROKEN: 0, ExitCode.UNDECIDED: 1, ExitCode.OK: 2}

_DISPLAY_ORDER = (
    Label.BROKEN,
    Label.BROKEN_UNDECIDED,
    Label.STILL_BROKEN,
    Label.UNCONFIRMED,
    Label.STILL_UNDECIDED,
    Label.FIXED,
    Label.NOW_KEPT,
    Label.NEW,
    Label.REMOVED,
    Label.UNCHANGED,
    Label.NOT_COMPARED,
)


def _severity(case: CaseComparison) -> ExitCode:
    """The exit code one case asks for. Only `must` and `must_never` promises count."""
    required = [change for change in case.changes if change.kind in REQUIRED_KINDS]
    if any(
        c.after is VerdictStatus.BROKEN and c.before is not VerdictStatus.BROKEN for c in required
    ):
        return ExitCode.PROMISE_BROKEN
    if any(c.label is Label.BROKEN_UNDECIDED for c in required):
        return ExitCode.UNDECIDED
    return ExitCode.OK


def diff_run(project_dir: Path, name: str, *, run_id: str | None = None) -> DiffReport:
    """Compare the run `run_id`, or the latest one, with the pin `name`.

    What changed is taken from the run as it was stored, not from the project
    files as they are now. Raises `UsageError` (exit 3) for no such pin or run,
    an incomplete run or one stored without fingerprints, and `ConfigError`
    (exit 3) if files of the pin or the run are missing or invalid.
    """
    pin = load_pin(project_dir, name)
    directory = pin_dir(project_dir, name)
    pinned = [load_case_run(directory, case_run, pin.run_id) for case_run in pin.case_runs]
    run = load_complete_run(project_dir, run_id, use="compared")
    return DiffReport(
        pin=pin,
        run_id=run.run_id,
        cases=compare_runs(
            pinned,
            run.case_runs,
            pinned_cases=pin.fingerprints.cases,
            project_cases=run.fingerprints.cases,
        ),
        changes=compare_projects(pin.fingerprints, run.fingerprints, pin.versions, run.versions),
    )
