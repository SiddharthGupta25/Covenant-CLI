"""`vow trial run`: select, expand, run and store the cases of a project (#28).

No checks, verdicts or gate yet: the summary says whether each run completed,
failed for an infrastructure reason, or completed with the agent raising.
Exit codes here are 0 and 4 only; verdict codes arrive with the checks.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from covenant.core.exit_codes import ExitCode, UsageError
from covenant.core.project_schema import ProjectConfig
from covenant.core.validation import validate_model
from covenant.core.yaml_loader import load_yaml_file
from covenant.services.lint import SUPPORTED_VERSIONS
from covenant.services.trial_expand import CaseRun, expand_case
from covenant.services.trial_run import CaseResult, TrialReport, case_mocks, run_cases
from covenant.services.trial_select import CaseSelector, load_cases, select_cases
from covenant.services.trial_store import allocate_run_id, new_run_id, run_dir, save_trace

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

    def to_records(self) -> list[dict[str, str]]:
        """One row per run in the shape `Printer.records` draws (the trace path is the detail
        when there is nothing to report)."""
        return [
            {"name": c.run_id, "status": c.status, "detail": c.detail or c.trace_file, "fix": ""}
            for c in self.cases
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
                }
                for c in self.cases
            ],
        }


def _summarise(result: CaseResult, project_dir: Path, run_id: str) -> CaseSummary:
    name = result.run.run_id
    trace_file = (run_dir(Path(), run_id) / f"{name}.yaml").as_posix()
    if result.failure is not None:
        return CaseSummary(name, FAILED, result.failure, trace_file)
    errors = result.trace.errors
    if errors:
        detail = "; ".join(f"turn {e.turn}: {e.kind}: {e.message}" for e in errors)
        return CaseSummary(name, AGENT_ERROR, detail, trace_file)
    return CaseSummary(name, COMPLETED, "", trace_file)


def _expand_selected(root: Path, selector: CaseSelector) -> list[CaseRun]:
    chosen = select_cases(load_cases(root), selector)
    return [run for case in chosen for run in expand_case(case, root)]


@dataclass(frozen=True)
class TrialPlan:
    """What a trial will run, decided before anything executes."""

    root: Path
    target: str
    runs: tuple[CaseRun, ...]

    @property
    def live_cases(self) -> tuple[str, ...]:
        """Runs whose case has no `mocks:` key, so every tool would run for real."""
        return tuple(r.run_id for r in self.runs if case_mocks(r) is None)


def plan_trial(root: Path, selector: CaseSelector) -> TrialPlan:
    """Load the config and the selected cases without running anything.

    Raises `UsageError` (exit 3) for a missing config, no matching case or a
    non-Python adapter, and `ConfigError` (exit 3) for invalid project files.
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
    return TrialPlan(root, agent.target, tuple(_expand_selected(root, selector)))


def execute_trial(plan: TrialPlan, now: datetime) -> TrialSummary:
    """Run a plan and store every trace.

    `now` names the run folder (timezone-aware; injected so tests need no clock);
    a folder that already exists gets a `-2`, `-3` ... suffix, never reused.
    Infrastructure failures do not raise: they are in the summary and its exit code.
    """
    project_dir = plan.root.resolve()
    report: TrialReport = asyncio.run(run_cases(plan.runs, plan.target, project_dir))

    # Claim the folder only if something ran, so an aborted run leaves no empty one.
    run_id = allocate_run_id(project_dir, now) if report.results else new_run_id(now)
    for result in report.results:
        save_trace(project_dir, run_id, result.run.run_id, result.trace)
    return TrialSummary(
        run_id=run_id,
        directory=run_dir(Path(), run_id).as_posix(),
        cases=tuple(_summarise(r, project_dir, run_id) for r in report.results),
        live_cases=plan.live_cases,
        aborted=report.aborted,
        exit_code=report.exit_code,
    )


def run_trial(root: Path, selector: CaseSelector, now: datetime) -> TrialSummary:
    """Plan and execute in one step, with no confirmation (callers that ask do it between)."""
    return execute_trial(plan_trial(root, selector), now)
