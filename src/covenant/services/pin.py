"""Turn a stored trial run into a pin (VL-51, VL-60, VL-61).

What was run comes from the run folder, never from the project files as they are
now; `vow.yaml` is read only to redact the note. Nothing here imports or calls
the agent.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

from covenant.core.exit_codes import UsageError
from covenant.core.pin import Pin, PinResults
from covenant.core.project_schema import ProjectConfig
from covenant.core.redaction import Redactor
from covenant.core.validation import validate_model
from covenant.core.verdict import VerdictStatus
from covenant.core.verdicts_file import VerdictsFile
from covenant.core.yaml_loader import load_yaml_file
from covenant.services.explain_runs import StoredRun, find_run
from covenant.services.lint import SUPPORTED_VERSIONS
from covenant.services.pin_store import pin_dir, save_pin
from covenant.services.trial_store import (
    MANIFEST_FILE,
    load_manifest,
    load_trace,
    load_verdicts,
)

_VERDICTS_SUFFIX = ".verdicts.yaml"


def pin_run(
    project_dir: Path,
    name: str,
    now: datetime,
    *,
    run_id: str | None = None,
    note: str = "",
) -> Pin:
    """Pin the run `run_id`, or the latest one, as `name`, and return the pin.

    The latest run is never passed over for an older one. `now` is the pin's
    creation time (timezone-aware). Raises `UsageError` (exit 3) for a bad or
    taken name, no such run, an incomplete run or one stored without
    fingerprints, and `ConfigError` (exit 3) if its files are missing or invalid.
    """
    pin_dir(project_dir, name)  # reject a bad name before reading anything
    run = find_run(project_dir, run_id)
    if run.incomplete:
        raise UsageError(
            f"Run {run.run_id} is incomplete and cannot be pinned. "
            "Finish a `vow trial run`, or choose another run with --run."
        )
    manifest = load_manifest(run.directory / MANIFEST_FILE)
    if manifest.versions is None or manifest.fingerprints is None:
        raise UsageError(
            f"Run {run.run_id} was stored before pins existed. Run `vow trial run` again."
        )
    stored = _case_runs(run)
    if not stored or len(stored) != manifest.runs_planned:
        raise UsageError(
            f"Run {run.run_id} holds {len(stored)} of {manifest.runs_planned} case runs "
            "and cannot be pinned. Run `vow trial run` again."
        )
    counts = Counter(v.status for verdicts in stored for v in verdicts.verdicts)
    pin = Pin(
        name=name,
        created=now,
        note=_redacted(project_dir, note),
        run_id=run.run_id,
        versions=manifest.versions,
        fingerprints=manifest.fingerprints,
        connection_level=min(verdicts.connection_level for verdicts in stored),
        results=PinResults(
            cases=len(stored),
            kept=counts[VerdictStatus.KEPT],
            broken=counts[VerdictStatus.BROKEN],
            undecided=counts[VerdictStatus.UNDECIDED],
        ),
        case_runs=[verdicts.case for verdicts in stored],
    )
    save_pin(project_dir, pin, run.directory)
    return pin


def _redacted(project_dir: Path, note: str) -> str:
    """`note` with the `privacy.redact` patterns of `vow.yaml` applied before it is stored."""
    config_path = project_dir / "vow.yaml"
    if not note or not config_path.is_file():
        return note
    config = validate_model(
        load_yaml_file(config_path, "vow.yaml"), ProjectConfig, SUPPORTED_VERSIONS
    )
    rules = config.privacy.redact
    return Redactor(rules.fields, rules.patterns).text(note)


def _case_runs(run: StoredRun) -> list[VerdictsFile]:
    """The verdicts of every case run in the folder, in name order, each with a readable trace."""
    stored = []
    for path in sorted(run.directory.glob(f"*{_VERDICTS_SUFFIX}")):
        case_run = path.name.removesuffix(_VERDICTS_SUFFIX)
        verdicts = load_verdicts(path)
        if (verdicts.case, verdicts.run_id) != (case_run, run.run_id):
            raise UsageError(f"{path.name} in run {run.run_id} belongs to another run or case.")
        load_trace(run.directory / f"{case_run}.yaml")
        stored.append(verdicts)
    return stored
