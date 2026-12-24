"""Find the stored runs that `vow explain` reads from `.covenance/runs/` (VL-92).

Run ids are `<UTC timestamp>` or `<UTC timestamp>-<n>` for later runs in the same
second (see `trial_store.allocate_run_id`). They are ordered by timestamp and
then by `n` as a number, because as text `-10` sorts before `-2`. Folders with
any other name are ignored. Nothing here imports or calls the agent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from covenance.core.exit_codes import UsageError
from covenance.services.trial_store import MANIFEST_FILE, load_manifest, run_dir, runs_dir

_RUN_ID = re.compile(r"(?P<stamp>[0-9]{8}T[0-9]{6}Z)(?:-(?P<attempt>[1-9][0-9]*))?")


@dataclass(frozen=True)
class StoredRun:
    """One run folder. `incomplete` is true unless `run.yaml` says it finished."""

    run_id: str
    directory: Path
    incomplete: bool


def _order(run_id: str) -> tuple[str, int] | None:
    """The sort key of a run id, or None if `run_id` is not one."""
    match = _RUN_ID.fullmatch(run_id)
    if match is None:
        return None
    return match["stamp"], int(match["attempt"] or 1)


def list_run_ids(project_dir: Path) -> list[str]:
    """Ids of the stored runs, newest first; empty when nothing has been stored."""
    runs = runs_dir(project_dir)
    if not runs.is_dir():
        return []
    ordered = [
        (key, entry.name)
        for entry in runs.iterdir()
        if entry.is_dir() and (key := _order(entry.name)) is not None
    ]
    return [name for _, name in sorted(ordered, reverse=True)]


def load_run(project_dir: Path, run_id: str) -> StoredRun:
    """Describe an existing run folder.

    A missing `run.yaml` (the process died right after claiming the folder, or
    the run predates the manifest) counts as incomplete. An invalid one raises
    `ConfigError` (exit 3).
    """
    directory = run_dir(project_dir, run_id)
    manifest = directory / MANIFEST_FILE
    incomplete = not manifest.exists() or load_manifest(manifest).incomplete
    return StoredRun(run_id=run_id, directory=directory, incomplete=incomplete)


def find_run(project_dir: Path, run_id: str | None = None) -> StoredRun:
    """The run called `run_id`, or the latest one.

    Raises `UsageError` (exit 3) when there are no runs or `run_id` is not one of
    them. Only listed ids are accepted, so `run_id` cannot name a path.
    """
    known = list_run_ids(project_dir)
    if not known:
        raise UsageError("No stored runs found. Run `vow trial run` first.")
    if run_id is None:
        return load_run(project_dir, known[0])
    if run_id not in known:
        raise UsageError(f"Unknown run id {run_id!r}. The latest run is {known[0]}.")
    return load_run(project_dir, run_id)
