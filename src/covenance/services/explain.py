"""Choose what `vow explain <promise-id>` shows (VL-92, VL-98, VL-99).

Reads `charter.yaml` and the stored trace and verdict files only, and never imports or
calls the agent. Every `broken` case run of the promise is shown, else every
`undecided` one, else the `kept` ones. When the latest run did not test the
promise (or the case asked for), the newest run that did is used instead.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from covenance.core.charter_schema import Charter, Promise
from covenance.core.exit_codes import UsageError
from covenance.core.project_schema import ProjectConfig
from covenance.core.validation import validate_model
from covenance.core.verdict import VerdictStatus
from covenance.core.verdicts_file import RecordedVerdict
from covenance.core.yaml_loader import load_yaml_file
from covenance.services.explain_evidence import Evidence, gather_evidence
from covenance.services.explain_rerun import Rerun, rerun_command
from covenance.services.explain_runs import StoredRun, find_run, list_run_ids, load_run
from covenance.services.lint import CHARTER_FILE, SUPPORTED_VERSIONS, VOW_FILE
from covenance.services.settings import resolve_settings
from covenance.services.trial_store import load_trace, load_verdicts

_VERDICTS_SUFFIX = ".verdicts.yaml"
_SHOWN_FIRST = (VerdictStatus.BROKEN, VerdictStatus.UNDECIDED, VerdictStatus.KEPT)


@dataclass(frozen=True)
class _Judged:
    """A stored verdict on the promise, before its trace is read."""

    case_run: str
    connection_level: int
    verdict: RecordedVerdict


@dataclass(frozen=True)
class ExplainedRun:
    """One case run's verdict on the promise and what in its trace supports it."""

    case_run: str
    connection_level: int
    verdict: RecordedVerdict
    evidence: Evidence
    rerun: Rerun


@dataclass(frozen=True)
class Explanation:
    """What there is to say about a promise.

    `run` and `status` are None, and `case_runs` empty, when the promise was not
    tested in any searched run. `fell_back` is true when `run` is older than the
    latest run because newer runs did not test it.
    """

    promise: Promise
    run: StoredRun | None = None
    status: VerdictStatus | None = None
    case_runs: tuple[ExplainedRun, ...] = ()
    fell_back: bool = False


def _load_promise(project_dir: Path, promise_id: str) -> Promise:
    path = project_dir / CHARTER_FILE
    if not path.is_file():
        raise UsageError(f"No {CHARTER_FILE} in {project_dir}. Run `vow init` first.")
    charter = validate_model(load_yaml_file(path, CHARTER_FILE), Charter, SUPPORTED_VERSIONS)
    for promise in charter.promises:
        if promise.id == promise_id:
            return promise
    known = ", ".join(p.id for p in charter.promises)
    raise UsageError(f"Unknown promise {promise_id!r}. {CHARTER_FILE} defines: {known}.")


def _context_steps(project_dir: Path, env: Mapping[str, str], option: int | None) -> int:
    """`explain.context_steps`: default, then `vow.yaml`, environment, command option."""
    path = project_dir / VOW_FILE
    if not path.is_file():
        raise UsageError(f"No {VOW_FILE} in {project_dir}. Run `vow init` first.")
    config = validate_model(load_yaml_file(path, VOW_FILE), ProjectConfig, SUPPORTED_VERSIONS)
    settings = resolve_settings(config, env, {"explain.context_steps": option})
    return settings.explain.context_steps


def _case_run_order(case_run: str) -> tuple[str, int]:
    """Sort key that puts row `--2` of a `for_each` case before row `--10`."""
    case, separator, row = case_run.rpartition("--")
    if separator and row.isdecimal():
        return case, int(row)
    return case_run, 0


def _case_runs(run: StoredRun, case_id: str | None) -> list[tuple[str, Path]]:
    """`(case run id, verdicts file)` of the run, narrowed to a case and its `for_each` rows."""
    wanted = None if case_id is None else re.compile(rf"{re.escape(case_id)}(--[0-9]+)?")
    found = [
        (path.name.removesuffix(_VERDICTS_SUFFIX), path)
        for path in run.directory.glob(f"*{_VERDICTS_SUFFIX}")
    ]
    return sorted(
        (item for item in found if wanted is None or wanted.fullmatch(item[0])),
        key=lambda item: _case_run_order(item[0]),
    )


def _verdicts_on(files: Sequence[tuple[str, Path]], promise_id: str) -> list[_Judged]:
    judged: list[_Judged] = []
    for case_run, path in files:
        stored = load_verdicts(path)
        judged.extend(
            _Judged(case_run, stored.connection_level, verdict)
            for verdict in stored.verdicts
            if verdict.promise == promise_id
        )
    return judged


def _select(found: Sequence[_Judged]) -> tuple[VerdictStatus, tuple[_Judged, ...]]:
    """The most serious status among `found` (not empty) and the case runs that have it."""
    for status in _SHOWN_FIRST:
        chosen = tuple(e for e in found if e.verdict.status is status)
        if chosen:
            return status, chosen
    raise ValueError("found must not be empty")


def _explain_run(
    project_dir: Path, run: StoredRun, judged: _Judged, context_steps: int
) -> ExplainedRun:
    path = run.directory / f"{judged.case_run}.yaml"
    trace = load_trace(path)
    try:
        evidence = gather_evidence(trace, judged.verdict, context_steps)
    except ValueError as error:
        raise UsageError(f"{path} does not match its verdicts file: {error}") from error
    rerun = rerun_command(project_dir, judged.case_run)
    return ExplainedRun(judged.case_run, judged.connection_level, judged.verdict, evidence, rerun)


def explain_promise(
    project_dir: Path,
    promise_id: str,
    run_id: str | None = None,
    case_id: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
    context_steps: int | None = None,
) -> Explanation:
    """Select the case runs that explain `promise_id`.

    With `run_id` only that run is searched. `case_id` narrows to one case (all
    its rows) or to one row such as `refund--2`.
    `env` is the process environment and `context_steps` the command option,
    both layered over `vow.yaml`. Raises `UsageError` (exit 3)
    for an unknown promise, run or case or when there are no runs, and
    `ConfigError` (exit 3) for an invalid charter, manifest, verdicts or trace
    file; a trace without the verdict's step is a `UsageError`.
    """
    promise = _load_promise(project_dir, promise_id)
    steps_before = _context_steps(project_dir, env or {}, context_steps)
    first = find_run(project_dir, run_id)
    searched = [first.run_id] if run_id is not None else list_run_ids(project_dir)
    case_seen = False
    for candidate in searched:
        run = first if candidate == first.run_id else load_run(project_dir, candidate)
        files = _case_runs(run, case_id)
        case_seen = case_seen or bool(files)
        found = _verdicts_on(files, promise_id)
        if found:
            status, chosen = _select(found)
            case_runs = tuple(
                _explain_run(project_dir, run, judged, steps_before) for judged in chosen
            )
            return Explanation(promise, run, status, case_runs, fell_back=run != first)
    if case_id is not None and not case_seen:
        where = f"run {first.run_id}" if run_id is not None else "any stored run"
        raise UsageError(f"Unknown case {case_id!r}: it is not in {where}.")
    return Explanation(promise)
