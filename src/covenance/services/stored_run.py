"""Read the case runs of a stored run or pin, refusing what cannot be trusted (VL-51).

Used by `pin save` and `trial diff`. Nothing here imports or calls the agent.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from covenance.core.exit_codes import UsageError
from covenance.core.fingerprint import Fingerprints
from covenance.core.project_schema import Versions
from covenance.core.verdicts_file import VerdictsFile
from covenance.services.explain_runs import find_run
from covenance.services.trial_store import (
    MANIFEST_FILE,
    load_manifest,
    load_trace,
    load_verdicts,
)

VERDICTS_SUFFIX = ".verdicts.yaml"


@dataclass(frozen=True)
class CompleteRun:
    """A finished run with everything that was recorded about it."""

    run_id: str
    directory: Path
    versions: Versions
    fingerprints: Fingerprints
    case_runs: list[VerdictsFile]
    """In case run name order."""


def load_case_run(directory: Path, case_run: str, run_id: str) -> VerdictsFile:
    """The stored verdicts of `case_run`, checked to belong to it and to `run_id`.

    Raises `ConfigError` (exit 3) if the file is missing or invalid and
    `UsageError` (exit 3) if it was stored for another run or case.
    """
    path = directory / f"{case_run}{VERDICTS_SUFFIX}"
    verdicts = load_verdicts(path)
    if (verdicts.case, verdicts.run_id) != (case_run, run_id):
        raise UsageError(f"{path.name} in {directory.name} belongs to another run or case.")
    return verdicts


def load_complete_run(project_dir: Path, run_id: str | None, *, use: str) -> CompleteRun:
    """The run `run_id`, or the latest one, which is never passed over for an older one.

    `use` completes "cannot be ..." in messages. Raises `UsageError` (exit 3)
    for no such run, an incomplete one or one stored without fingerprints, and
    `ConfigError` (exit 3) if its files are missing or invalid.
    """
    run = find_run(project_dir, run_id)
    if run.incomplete:
        raise UsageError(
            f"Run {run.run_id} is incomplete and cannot be {use}. "
            "Finish a `vow trial run`, or choose another run with --run."
        )
    manifest = load_manifest(run.directory / MANIFEST_FILE)
    if manifest.versions is None or manifest.fingerprints is None:
        raise UsageError(
            f"Run {run.run_id} was stored before pins existed. Run `vow trial run` again."
        )
    stored = []
    for path in sorted(run.directory.glob(f"*{VERDICTS_SUFFIX}")):
        case_run = path.name.removesuffix(VERDICTS_SUFFIX)
        verdicts = load_case_run(run.directory, case_run, run.run_id)
        load_trace(run.directory / f"{case_run}.yaml")
        stored.append(verdicts)
    if not stored or len(stored) != manifest.runs_planned:
        raise UsageError(
            f"Run {run.run_id} holds {len(stored)} of {manifest.runs_planned} case runs "
            f"and cannot be {use}. Run `vow trial run` again."
        )
    return CompleteRun(run.run_id, run.directory, manifest.versions, manifest.fingerprints, stored)
