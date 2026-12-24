"""`vow trial run`: select, expand, run, judge and store the cases of a project (#28, #29).

Each run's trace is stored, then the promises its case tests are checked and the
verdicts stored next to it. Checks judge the raw trace; everything stored or
returned in the summary is redacted first (`privacy.redact`). The summary says
whether each run completed, failed for an infrastructure reason, or completed
with the agent raising, and gives each promise's combined status. No gate yet:
the exit code follows the required promises.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Literal

from covenance.adapters.python_adapter import ToolCheck
from covenance.core.charter_schema import Charter, Promise
from covenance.core.checks import CheckRegistry
from covenance.core.checks.builtin import builtin_registry
from covenance.core.exit_codes import ExitCode, UsageError
from covenance.core.fingerprint import Fingerprints
from covenance.core.gate_eval import GateResult, PromiseOutcome, evaluate_gate
from covenance.core.gate_schema import Gate
from covenance.core.located_error import ConfigError
from covenance.core.project_schema import Limits, ProjectConfig, Versions
from covenance.core.redaction import Redactor
from covenance.core.run_manifest import RunManifest
from covenance.core.trace import Usage
from covenance.core.validation import validate_model
from covenance.core.verdict import Verdict, VerdictStatus
from covenance.core.verdicts_file import VerdictsFile
from covenance.core.yaml_loader import LoadedYaml, load_yaml_file
from covenance.services.check_files import resolve_schema_files
from covenance.services.check_plugins import load_registry
from covenance.services.declarations import declaration_check
from covenance.services.fingerprints import project_fingerprints
from covenance.services.lint import CHARTER_FILE, GATE_FILE, SUPPORTED_VERSIONS
from covenance.services.project_checks import (
    ProjectCheckFailure,
    add_project_checks,
    param_errors,
)
from covenance.services.settings import env_var_name, resolve_settings
from covenance.services.trial_expand import CaseRun, expand_case
from covenance.services.trial_run import CaseResult, TrialReport, case_mocks, run_cases
from covenance.services.trial_select import CaseSelector, ProjectCase, load_cases, select_cases
from covenance.services.trial_store import (
    allocate_run_id,
    new_run_id,
    run_dir,
    save_manifest,
    save_trace,
    save_verdicts,
)
from covenance.services.trial_verdicts import (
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
    usage: Usage = field(default_factory=Usage)
    """Tokens and seconds the run used (all turns, zero if the agent reported none)."""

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
    gate: GateResult | None = None
    """The `gate.yaml` rules judged over every verdict; None when the project has no gate."""
    cost_warning: str | None = None
    """Why a `limits.max_cost_usd` that the user set was not (fully) enforced; None otherwise."""
    incomplete: bool = False
    """True when the run was interrupted or aborted, so some planned runs never ran."""
    runs_planned: int = 0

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

    def gate_records(self) -> list[dict[str, str]]:
        """One row per gate rule (empty without a gate): status, then limit and action."""
        if self.gate is None:
            return []
        return [
            {
                "name": r.parameter,
                "status": r.status.value,
                "detail": f"{r.message} [{r.action}]",
                "fix": "",
            }
            for r in self.gate.rules
        ]

    def to_data(self) -> dict[str, object]:
        """The whole summary as plain data, for JSON and YAML output."""
        return {
            "run_id": self.run_id,
            "directory": self.directory,
            "exit_code": int(self.exit_code),
            "aborted": self.aborted,
            "incomplete": self.incomplete,
            "runs_planned": self.runs_planned,
            "runs_done": len(self.cases),
            "gate": None if self.gate is None else _gate_data(self.gate),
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


def _gate_data(gate: GateResult) -> dict[str, object]:
    return {
        "rules": [
            {
                "parameter": r.parameter,
                "status": r.status.value,
                "action": r.action,
                "limit_kind": r.limit_kind,
                "limit": r.limit,
                "value": r.value,
                "samples": r.samples,
                "message": r.message,
            }
            for r in gate.rules
        ]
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
    shared = (*files, result.level, verdicts, result.trace.usage)
    if result.failure is not None:
        return CaseSummary(name, FAILED, result.failure, *shared)
    errors = result.trace.errors
    if errors:
        detail = "; ".join(f"turn {e.turn}: {e.kind}: {e.message}" for e in errors)
        return CaseSummary(name, AGENT_ERROR, detail, *shared)
    return CaseSummary(name, COMPLETED, "", *shared)


def _expand_selected(
    root: Path, cases: Sequence[ProjectCase], selector: CaseSelector
) -> list[CaseRun]:
    chosen = select_cases(cases, selector)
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
    gate: Gate | None = None
    """The validated `gate.yaml`, or None when the project has none."""
    redactor: Redactor = field(default_factory=Redactor)
    """The `privacy.redact` rules from `vow.yaml`."""
    check_tools: ToolCheck | None = None
    """Rejects a `@tool` that contradicts `vow.yaml` before the agent is called."""
    project_checks: dict[str, str] = field(default_factory=dict)
    """`checks:` from `vow.yaml`; `load_project_checks` imports them."""
    charter_source: LoadedYaml | None = None
    """`charter.yaml` with its positions, to locate a bad check parameter."""
    limits: Limits = field(default_factory=Limits)
    """The step, time and cost limits of each case run."""
    cost_limit_set: bool = False
    """True when `vow.yaml` or the environment sets `max_cost_usd`, not just the default."""
    versions: Versions = field(default_factory=Versions)
    fingerprints: Fingerprints | None = None
    """What this plan judges, taken now so that later edits are not attributed to the run."""

    @property
    def live_cases(self) -> tuple[str, ...]:
        """Runs whose case has no `mocks:` key, so every tool would run for real."""
        return tuple(r.run_id for r in self.runs if case_mocks(r) is None)


def plan_trial(
    root: Path, selector: CaseSelector, env: Mapping[str, str] | None = None
) -> TrialPlan:
    """Load the config and the selected cases without running anything.

    Raises `UsageError` (exit 3) for a missing config or charter, no matching
    case, a case that tests a promise the charter lacks, or a non-Python
    adapter, and `ConfigError` (exit 3) for invalid project files or settings.
    `env` holds the `COVENANCE_*` overrides of `vow.yaml` settings.
    """
    config_path = root / "vow.yaml"
    if not config_path.is_file():
        raise UsageError(f"No vow.yaml in {root}. Run `vow init` first.")
    loaded = load_yaml_file(config_path, "vow.yaml")
    config = validate_model(loaded, ProjectConfig, SUPPORTED_VERSIONS)
    limits = resolve_settings(config, env or {}, {}).limits
    agent = config.agent
    if agent.adapter != "python" or not isinstance(agent.target, str):
        raise UsageError(f"The {agent.adapter} adapter is not available for trials yet.")
    charter_path = root / CHARTER_FILE
    if not charter_path.is_file():
        raise UsageError(f"No {CHARTER_FILE} in {root}. Run `vow init` first.")
    charter_source = load_yaml_file(charter_path, CHARTER_FILE)
    charter = resolve_schema_files(
        validate_model(charter_source, Charter, SUPPORTED_VERSIONS), root
    )
    gate_path = root / GATE_FILE
    gate = (
        validate_model(load_yaml_file(gate_path, GATE_FILE), Gate, SUPPORTED_VERSIONS)
        if gate_path.is_file()
        else None
    )
    cases = load_cases(root)
    runs = tuple(_expand_selected(root, cases, selector))
    _require_known_promises(runs, charter)
    return TrialPlan(
        root,
        agent.target,
        runs,
        charter,
        selector.is_empty,
        declares_tools=bool(config.tools),
        gate=gate,
        redactor=Redactor(config.privacy.redact.fields, config.privacy.redact.patterns),
        check_tools=declaration_check(loaded, config),
        project_checks=config.checks,
        charter_source=charter_source,
        limits=limits,
        cost_limit_set=_sets_cost_limit(config, env or {}),
        versions=config.versions,
        fingerprints=project_fingerprints(root, loaded, charter_source, charter, cases),
    )


def _sets_cost_limit(config: ProjectConfig, env: Mapping[str, str]) -> bool:
    """Read from `vow.yaml` as written: resolving the settings marks every field as set."""
    in_file = "max_cost_usd" in config.limits.model_fields_set
    return in_file or bool(env.get(env_var_name("limits.max_cost_usd"), "").strip())


def _cost_warning(plan: TrialPlan, cases: Sequence[CaseSummary]) -> str | None:
    """Say why a cost limit the user set could not be applied to these runs, if it could not."""
    if not plan.cost_limit_set or not cases:
        return None
    prefix = "limits.max_cost_usd was not enforced"
    if plan.limits.input_per_1k is None:  # the schema keeps the two prices together
        return f"{prefix}: set limits.input_per_1k and limits.output_per_1k in vow.yaml."
    partial = [
        f"{c.run_id} ({c.usage.unmetered_calls} model call(s))"
        for c in cases
        if c.usage.unmetered_calls
    ]
    unmeasured = [
        c.run_id
        for c in cases
        if not (c.usage.unmetered_calls or c.usage.input_tokens or c.usage.output_tokens)
    ]
    warnings = []
    if partial:
        warnings.append(
            f"{prefix} in full for {', '.join(partial)}: some model calls reported no usage, "
            "so their cost was not counted."
        )
    if unmeasured:
        warnings.append(
            f"{prefix} for {', '.join(unmeasured)}: no token usage was recorded; "
            "report it with covenance.record_usage."
        )
    return " ".join(warnings) or None


def load_project_checks(
    plan: TrialPlan, registry: CheckRegistry
) -> tuple[ProjectCheckFailure, ...]:
    """Import the plan's project checks into `registry` and validate their parameters.

    Call it before `execute_trial`, so a mistake stops the run before the agent
    is called. Returns the checks that did not load (their promises will be
    `undecided`). Raises `ConfigError` (exit 3), located in `charter.yaml`, for
    invalid parameters.
    """
    failures = add_project_checks(registry, plan.project_checks, plan.root)
    errors = []
    for index, promise in enumerate(plan.charter.promises):
        check = registry.get(promise.check.type)
        if check is None or promise.check.type not in plan.project_checks:
            continue
        assert plan.charter_source is not None  # set together with project_checks
        errors.extend(param_errors(plan.charter_source, index, promise.check, check))
    if errors:
        raise ConfigError(errors)
    return failures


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


class _Recorder:
    """Stores each run as it finishes, so an interrupt loses nothing that completed.

    The run folder is claimed when the first run finishes (or at the end of an
    interrupted run), and `run.yaml` says `incomplete` from then until the run
    ends normally, so a process that dies midway still reads as incomplete.
    """

    def __init__(
        self, plan: TrialPlan, project_dir: Path, now: datetime, checks: CheckRegistry
    ) -> None:
        self._plan = plan
        self._dir = project_dir
        self._now = now
        self._checks = checks
        self._promises: dict[str, Promise] = {p.id: p for p in plan.charter.promises}
        self._kinds = {pid: p.kind for pid, p in self._promises.items()}
        self._run_id: str | None = None
        self.summaries: list[CaseSummary] = []
        self.verdicts: list[Verdict] = []

    def claim(self) -> str:
        """The run id, claiming the folder and writing the `incomplete` manifest on first use."""
        if self._run_id is None:
            self._run_id = allocate_run_id(self._dir, self._now)
            self._write_manifest("incomplete")
        return self._run_id

    @property
    def run_id(self) -> str:
        """The claimed run id, or the id a run started now would get when nothing was stored."""
        return self._run_id if self._run_id is not None else new_run_id(self._now)

    def _write_manifest(self, status: Literal["complete", "incomplete"]) -> None:
        if self._run_id is not None:
            save_manifest(
                self._dir,
                RunManifest(
                    run_id=self._run_id,
                    status=status,
                    runs_planned=len(self._plan.runs),
                    runs_done=len(self.summaries),
                    versions=self._plan.versions,
                    fingerprints=self._plan.fingerprints,
                ),
            )

    def record(self, result: CaseResult) -> None:
        """Store a finished run's trace and verdicts and keep its summary, all redacted."""
        run_id = self.claim()
        case_run = result.run.run_id
        redactor = self._plan.redactor.for_trace(result.trace)
        masked = replace(
            result,
            trace=redactor.trace(result.trace),
            failure=None if result.failure is None else redactor.text(result.failure),
        )
        save_trace(self._dir, run_id, case_run, masked.trace)
        verdicts = evaluate_run(
            promises=self._promises,
            tests=result.run.case.model.tests,
            case=case_run,
            trace=result.trace,
            level=result.level,
            finished=result.failure is None,
            registry=self._checks,
        )
        verdicts = [redactor.verdict(v) for v in verdicts]  # judged raw, stored masked
        save_verdicts(
            self._dir,
            VerdictsFile.of(
                run_id=run_id,
                case=case_run,
                connection_level=result.level,
                verdicts=verdicts,
                kinds=self._kinds,
            ),
        )
        self.verdicts.extend(verdicts)
        self.summaries.append(_summarise(masked, run_id, tuple(verdicts)))
        self._write_manifest("incomplete")

    def finish(self, *, complete: bool, claim: bool) -> None:
        """Write the final manifest. `claim` forces a folder even when no run finished."""
        if claim:
            self.claim()
        self._write_manifest("complete" if complete else "incomplete")


def execute_trial(
    plan: TrialPlan, now: datetime, registry: CheckRegistry | None = None
) -> TrialSummary:
    """Run a plan, store every trace and judge each run against the charter and the gate.

    `now` names the run folder (timezone-aware; injected so tests need no clock);
    a folder that already exists gets a `-2`, `-3` ... suffix, never reused.
    `registry` holds the check types (the built-in ones by default).
    Each run is stored as soon as it finishes. An interrupt (Ctrl-C) keeps the
    finished runs and marks the run `incomplete` (never exit 0).
    A `@tool` that contradicts `vow.yaml` raises `ConfigError` (exit 3) before the
    agent is called, so nothing runs or is stored.
    Infrastructure failures do not raise: they are in the summary and its exit code,
    and a failed run's verdicts are never `kept`.
    """
    project_dir = plan.root.resolve()
    checks = registry if registry is not None else builtin_registry()
    recorder = _Recorder(plan, project_dir, now, checks)
    report: TrialReport = asyncio.run(
        run_cases(
            plan.runs,
            plan.target,
            project_dir,
            on_result=recorder.record,
            check_tools=plan.check_tools,
            limits=plan.limits,
        )
    )
    incomplete = report.interrupted or report.aborted is not None
    # An aborted run with nothing stored leaves no empty folder; an interrupted one always has one.
    recorder.finish(complete=not incomplete, claim=report.interrupted)

    statuses = summarise_promises(plan.charter.promises, recorder.verdicts, full_run=plan.full_run)
    gate = (
        evaluate_gate(
            plan.gate,
            [PromiseOutcome(p.promise, p.kind, p.status, p.runs) for p in statuses],
            recorder.verdicts,
        )
        if plan.gate is not None
        else None
    )
    run_id = recorder.run_id
    return TrialSummary(
        run_id=run_id,
        directory=run_dir(Path(), run_id).as_posix(),
        cases=tuple(recorder.summaries),
        live_cases=plan.live_cases,
        aborted=None if report.aborted is None else plan.redactor.text(report.aborted),
        exit_code=trial_exit_code(
            statuses,
            infrastructure_failed=report.exit_code is ExitCode.ENVIRONMENT_FAILURE,
            gate=gate,
            incomplete=incomplete,
        ),
        promises=tuple(statuses),
        level_warnings=(
            tuple(c.run_id for c in recorder.summaries if c.level == 1)
            if plan.declares_tools
            else ()
        ),
        gate=gate,
        cost_warning=_cost_warning(plan, recorder.summaries),
        incomplete=incomplete,
        runs_planned=len(plan.runs),
    )


def run_trial(root: Path, selector: CaseSelector, now: datetime) -> TrialSummary:
    """Plan and execute in one step, with no confirmation (callers that ask do it between)."""
    plan = plan_trial(root, selector)
    registry = load_registry().registry
    load_project_checks(plan, registry)
    return execute_trial(plan, now, registry)
