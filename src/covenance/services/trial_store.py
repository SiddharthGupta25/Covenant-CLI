"""Store the trace of each run as YAML under `.covenance/runs/<run-id>/` (VL-04, VL-25).

One file per `CaseRun`, named `<case-run-id>.yaml`. Case ids are restricted to
`[a-z0-9-]`, so they are safe file names on every OS. Files declare
`version: 1` like every other YAML file and load back through the same
validation as project files, so a hand-edited or corrupt trace is a located
error (exit 3) rather than a crash. These functions write what they are given:
callers redact first (see services/trial.py).
"""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from covenance.core.run_manifest import MANIFEST_VERSION, RunManifest
from covenance.core.trace import Trace
from covenance.core.validation import validate_model
from covenance.core.verdicts_file import VERDICTS_VERSION, VerdictsFile
from covenance.core.yaml_loader import load_yaml_file
from covenance.services.init_templates import STATE_DIR

TRACE_VERSION = 1
RUNS_DIR = "runs"
MANIFEST_FILE = "run.yaml"
_RUN_ID_FORMAT = "%Y%m%dT%H%M%SZ"


class TraceFile(Trace):
    """A stored trace: the trace fields plus the mandatory `version`."""

    version: int


def new_run_id(now: datetime) -> str:
    """A run id such as `20261219T101500Z`. `now` must be timezone-aware."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(UTC).strftime(_RUN_ID_FORMAT)


def allocate_run_id(project_dir: Path, now: datetime) -> str:
    """Claim a run folder that did not exist before and return its id.

    The id is `new_run_id(now)`, or that with `-2`, `-3`, ... when the folder is
    taken, so two runs in the same second (or two processes) never share one.
    `mkdir` without `exist_ok` is the atomic claim.
    """
    base = new_run_id(now)
    attempt = 1
    while True:
        run_id = base if attempt == 1 else f"{base}-{attempt}"
        try:
            run_dir(project_dir, run_id).mkdir(parents=True)
        except FileExistsError:
            attempt += 1
            continue
        return run_id


def runs_dir(project_dir: Path) -> Path:
    """The folder holding one folder per `vow trial run`."""
    return project_dir / STATE_DIR / RUNS_DIR


def run_dir(project_dir: Path, run_id: str) -> Path:
    """The folder holding every trace of one `vow trial run`."""
    return runs_dir(project_dir) / run_id


def write_yaml(path: Path, data: dict[str, Any]) -> None:
    """Write `data` as block-style YAML with LF endings, creating the folder."""
    yaml = YAML(typ="safe")
    yaml.default_flow_style = False
    yaml.sort_base_mapping_type_on_output = False  # type: ignore[assignment]
    buffer = io.StringIO()
    yaml.dump(data, buffer)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(buffer.getvalue(), encoding="utf-8", newline="\n")


def save_trace(project_dir: Path, run_id: str, case_run_id: str, trace: Trace) -> Path:
    """Write `trace` and return its path. Creates folders; overwrites an existing file."""
    path = run_dir(project_dir, run_id) / f"{case_run_id}.yaml"
    write_yaml(path, {"version": TRACE_VERSION, **trace.model_dump(mode="json")})
    return path


def save_verdicts(project_dir: Path, verdicts: VerdictsFile) -> Path:
    """Write the verdicts next to the run's trace as `<case-run-id>.verdicts.yaml`.

    Case ids are `[a-z0-9-]`, so a trace file `<id>.yaml` never collides with it.
    """
    path = run_dir(project_dir, verdicts.run_id) / f"{verdicts.case}.verdicts.yaml"
    write_yaml(path, verdicts.model_dump(mode="json"))
    return path


def load_verdicts(path: Path) -> VerdictsFile:
    """Read stored verdicts. Raises `ConfigError` (exit 3) if missing, unreadable or invalid."""
    return validate_model(load_yaml_file(path), VerdictsFile, {VERDICTS_VERSION})


def load_trace(path: Path) -> Trace:
    """Read a stored trace. Raises `ConfigError` (exit 3) if missing, unreadable or invalid."""
    stored = validate_model(load_yaml_file(path), TraceFile, {TRACE_VERSION})
    return Trace.model_validate(stored.model_dump(exclude={"version"}))


def save_manifest(project_dir: Path, manifest: RunManifest) -> Path:
    """Write `run.yaml` in the run folder (overwriting the earlier one) and return its path."""
    path = run_dir(project_dir, manifest.run_id) / MANIFEST_FILE
    write_yaml(path, manifest.model_dump(mode="json"))
    return path


def load_manifest(path: Path) -> RunManifest:
    """Read a run manifest. Raises `ConfigError` (exit 3) if missing, unreadable or invalid."""
    return validate_model(load_yaml_file(path), RunManifest, {MANIFEST_VERSION})
