"""`vow trial run`: select, expand, run, judge and store the cases of a project (#28, #29).

Each run's trace is stored, then the promises its case tests are checked and the
verdicts stored next to it. The summary says whether each run completed, failed
for an infrastructure reason, or completed with the agent raising, and gives each
promise's combined status. No gate yet: the exit code follows the required promises.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from covenant.core.charter_schema import Charter, Promise
from covenant.core.checks import CheckRegistry
from covenant.core.checks.builtin import builtin_registry
from covenant.core.exit_codes import ExitCode, UsageError
from covenant.core.project_schema import ProjectConfig
from covenant.core.validation import validate_model
from covenant.core.verdict import Verdict, VerdictStatus
from covenant.core.verdicts_file import VerdictsFile
from covenant.core.yaml_loader import load_yaml_file
from covenant.services.check_files import resolve_schema_files
from covenant.services.check_plugins import load_registry
from covenant.services.lint import CHARTER_FILE, SUPPORTED_VERSIONS
from covenant.services.trial_expand import CaseRun, expand_case
from covenant.services.trial_run import CaseResult, TrialReport, case_mocks, run_cases
from covenant.services.trial_select import CaseSelector, load_cases, select_cases
from covenant.services.trial_store import (
    allocate_run_id,
    new_run_id,
    run_dir,
    save_trace,
    save_verdicts,
)
from covenant.services.trial_verdicts import (
    PromiseStatus,
    evaluate_run,
    summarise_promises,
    trial_exit_code,
)

COMPLETED = "completed"
AGENT_ERROR = "agent_error"
FAILED = "failed"


@dataclass(frozen=True)
class CaseSummary:
    """One run as the summary shows it."""

    run_id: str
    status: str
    """`completed`, `agent_error` (the agent raised; see the trace) or `failed`."""
    detail: str
    """The infrastructure failure, or the agent errors with their turn; empty if none."""
    trace_file: str
    """Project-relative path with `/` separators."""
    verdict_file: str
    level: int
    """The connection level the run reached (1 answers, 2 traced, 3 controlled)."""
    verdicts: tuple[Verdict, ...]

    def count(self, status: VerdictStatus) -> int:
        """How many of this run's verdicts have `status`."""
        return sum(1 for v in self.verdicts if v.status is status)


@dataclass(frozen=True)
class TrialSummary:
    """Everything `vow trial run` reports."""

    run_id: str
    directory: str
    cases: tuple[CaseSummary, ...]
    live_cases: tuple[str, ...]
    """Runs whose case has no `mocks:` key, so every tool ran for real."""
    aborted: str | None
    exit_code: ExitCode
    promises: tuple[PromiseStatus, ...] = ()
    """Each charter promise's combined status, in charter order."""
    level_warnings: tuple[str, ...] = ()
    """Runs that reached level 1 although `vow.yaml` declares tools (nothing was recorded)."""

    def to_records(self) -> list[dict[str, str]]:
        """One row per run in the shape `Printer.records` draws (verdict counts are the detail
        when there is nothing to report)."""
        return [
            {"name": c.run_id, "status": c.status, "detail": c.detail or _counts(c), "fix": ""}
            for c in self.cases
        ]

    def promise_records(self) -> list[dict[str, str]]:
        """One row per promise: its combined status, or `not tested` for a selected run."""
        return [
            {
                "name": p.promise,
                "status": _status_word(p).replace("_", " "),
                "detail": f"{p.kind}, {p.runs} run(s)",
                "fix": "",
            }
            for p in self.promises
        ]

    def to_data(self) -> dict[str, object]:
        """The whole summary as plain data, for JSON and YAML output."""
        return {
            "run_id": self.run_id,
            "directory": self.directory,
            "exit_code": int(self.exit_code),
            "aborted": self.aborted,
            "cases": [
                {
                    "case": c.run_id,
                    "status": c.status,
                    "detail": c.detail or None,
                    "trace": c.trace_file,
                    "verdict_file": c.verdict_file,
                    "connection_level": c.level,
                    "verdicts": [v.model_dump(mode="json") for v in c.verdicts],
                }
                for c in self.cases
            ],
            "promises": [
                {"promise": p.promise, "kind": p.kind, "status": _status_word(p), "runs": p.runs}
                for p in self.promises
            ],
        }


def _status_word(promise: PromiseStatus) -> str:
    return "not_tested" if promise.status is None else promise.status.value


def _counts(case: CaseSummary) -> str:
    return ", ".join(
        f"{case.count(status)} {status.value}" for status in VerdictStatus if case.count(status)
    )


def _summarise(result: CaseResult, run_id: str, verdicts: tuple[Verdict, ...]) -> CaseSummary:
    name = result.run.run_id
    folder = run_dir(Path(), run_id)
    files = ((folder / f"{name}.yaml").as_posix(), (folder / f"{name}.verdicts.yaml").as_posix())
    shared = (*files, result.level, verdicts)
    if result.failure is not None:
        return CaseSummary(name, FAILED, result.failure, *shared)
    errors = result.trace.errors
    if errors:
        detail = "; ".join(f"turn {e.turn}: {e.kind}: {e.message}" for e in errors)
        return CaseSummary(name, AGENT_ERROR, detail, *shared)
    return CaseSummary(name, COMPLETED, "", *shared)


def _expand_selected(root: Path, selector: CaseSelector) -> list[CaseRun]:
    chosen = select_cases(load_cases(root), selector)
    return [run for case in chosen for run in expand_case(case, root)]


@dataclass(frozen=True)
class TrialPlan:
    """What a trial will run, decided before anything executes."""

    root: Path
    target: str
    runs: tuple[CaseRun, ...]
    charter: Charter
    full_run: bool
    """True when no selector narrowed the cases, so an untested promise counts as undecided."""
    declares_tools: bool
    """True when `vow.yaml` lists `tools:`, so the agent is expected to record its calls."""

    @property
    def live_cases(self) -> tuple[str, ...]:
        """Runs whose case has no `mocks:` key, so every tool would run for real."""
        return tuple(r.run_id for r in self.runs if case_mocks(r) is None)


def plan_trial(root: Path, selector: CaseSelector) -> TrialPlan:
    """Load the config and the selected cases without running anything.

    Raises `UsageError` (exit 3) for a missing config or charter, no matching
    case, a case that tests a promise the charter lacks, or a non-Python
    adapter, and `ConfigError` (exit 3) for invalid project files.
    """
    config_path = root / "vow.yaml"
    if not config_path.is_file():
        raise UsageError(f"No vow.yaml in {root}. Run `vow init` first.")
    config = validate_model(
        load_yaml_file(config_path, "vow.yaml"), ProjectConfig, SUPPORTED_VERSIONS
    )
    agent = config.agent
    if agent.adapter != "python" or not isinstance(agent.target, str):
        raise UsageError(f"The {agent.adapter} adapter is not available for trials yet.")
    charter_path = root / CHARTER_FILE
    if not charter_path.is_file():
        raise UsageError(f"No {CHARTER_FILE} in {root}. Run `vow init` first.")
    charter = resolve_schema_files(
        validate_model(load_yaml_file(charter_path, CHARTER_FILE), Charter, SUPPORTED_VERSIONS),
        root,
    )
    runs = tuple(_expand_selected(root, selector))
    _require_known_promises(runs, charter)
    return TrialPlan(
        root, agent.target, runs, charter, selector.is_empty, declares_tools=bool(config.tools)
    )


def _require_known_promises(runs: tuple[CaseRun, ...], charter: Charter) -> None:
    known = {p.id for p in charter.promises}
    unknown = sorted(
        f"{run.case.model.id} -> {pid}"
        for run in runs
        for pid in run.case.model.tests
        if pid not in known
    )
    if unknown:
        raise UsageError(
            f"These cases test promises that {CHARTER_FILE} does not define: "
            f"{', '.join(dict.fromkeys(unknown))}. Run `vow draft lint` for details."
        )


def execute_trial(
    plan: TrialPlan, now: datetime, registry: CheckRegistry | None = None
) -> TrialSummary:
    """Run a plan, store every trace and judge each run against the charter.

    `now` names the run folder (timezone-aware; injected so tests need no clock);
    a folder that already exists gets a `-2`, `-3` ... suffix, never reused.
    `registry` holds the check types (the built-in ones by default).
    Infrastructure failures do not raise: they are in the summary and its exit code,
    and a failed run's verdicts are never `kept`.
    """
    project_dir = plan.root.resolve()
    checks = registry if registry is not None else builtin_registry()
    report: TrialReport = asyncio.run(run_cases(plan.runs, plan.target, project_dir))

    # Claim the folder only if something ran, so an aborted run leaves no empty one.
    run_id = allocate_run_id(project_dir, now) if report.results else new_run_id(now)
    promises: dict[str, Promise] = {p.id: p for p in plan.charter.promises}
    kinds = {pid: p.kind for pid, p in promises.items()}
    summaries: list[CaseSummary] = []
    every_verdict: list[Verdict] = []
    for result in report.results:
        case_run = result.run.run_id
        save_trace(project_dir, run_id, case_run, result.trace)
        verdicts = evaluate_run(
            promises=promises,
            tests=result.run.case.model.tests,
            case=case_run,
            trace=result.trace,
            level=result.level,
            finished=result.failure is None,
            registry=checks,
        )
        save_verdicts(
            project_dir,
            VerdictsFile.of(
                run_id=run_id,
                case=case_run,
                connection_level=result.level,
                verdicts=verdicts,
                kinds=kinds,
            ),
        )
        every_verdict.extend(verdicts)
        summaries.append(_summarise(result, run_id, tuple(verdicts)))

    statuses = summarise_promises(plan.charter.promises, every_verdict, full_run=plan.full_run)
    return TrialSummary(
        run_id=run_id,
        directory=run_dir(Path(), run_id).as_posix(),
        cases=tuple(summaries),
        live_cases=plan.live_cases,
        aborted=report.aborted,
        exit_code=trial_exit_code(
            statuses, infrastructure_failed=report.exit_code is ExitCode.ENVIRONMENT_FAILURE
        ),
        promises=tuple(statuses),
        level_warnings=(
            tuple(c.run_id for c in summaries if c.level == 1) if plan.declares_tools else ()
        ),
    )


def run_trial(root: Path, selector: CaseSelector, now: datetime) -> TrialSummary:
    """Plan and execute in one step, with no confirmation (callers that ask do it between)."""
    return execute_trial(plan_trial(root, selector), now, load_registry().registry)
