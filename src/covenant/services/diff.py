"""Compare a stored trial run with a pin (VL-51, VL-70). Reads stored files only."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from covenant.core.compare import (
    CaseComparison,
    ProjectChanges,
    compare_projects,
    compare_runs,
)
from covenant.core.pin import Pin
from covenant.services.pin_store import load_pin, pin_dir
from covenant.services.stored_run import load_case_run, load_complete_run


@dataclass(frozen=True)
class DiffReport:
    """A run set against a pin."""

    pin: Pin
    run_id: str
    cases: list[CaseComparison]
    """In case id order."""
    changes: ProjectChanges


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
