"""`vow trial run`: thin CLI wrapper over the trial service."""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from covenance.cli.help import VowCommand
from covenance.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenance.cli.output import OutputFormat, Printer
from covenance.cli.terminal import is_terminal
from covenance.cli.theme import BROKEN, KEPT, UNDECIDED
from covenance.core.exit_codes import ExitCode, UsageError, VerdictExit
from covenance.core.verdict import VerdictStatus
from covenance.services.check_plugins import load_registry
from covenance.services.trial import (
    AGENT_ERROR,
    FAILED,
    TrialPlan,
    TrialSummary,
    execute_trial,
    load_project_checks,
    plan_trial,
)
from covenance.services.trial_report import build_report, entry_records, full_data, totals_lines
from covenance.services.trial_select import CaseSelector

PathArg = Annotated[Path, typer.Argument(help="Project directory. Defaults to the current one.")]
CaseOpt = Annotated[
    list[str] | None, typer.Option("--case", help="Run the case with this id (repeatable).")
]
TagOpt = Annotated[
    list[str] | None, typer.Option("--tag", help="Run cases with this tag (repeatable).")
]
PromiseOpt = Annotated[
    list[str] | None,
    typer.Option("--promise", help="Run cases that test this promise id (repeatable)."),
]
FileOpt = Annotated[
    list[str] | None,
    typer.Option("--file", help="Run cases whose file matches this glob, e.g. 'cases/refund*'."),
]

YesOpt = Annotated[
    bool,
    typer.Option(
        "--yes", "-y", help="Run cases that have no `mocks:` (real tools) without asking."
    ),
]

_STYLES = {
    FAILED: BROKEN,
    AGENT_ERROR: UNDECIDED,
    "kept": KEPT,
    "broken": BROKEN,
    "undecided": UNDECIDED,
}
_EXIT_MESSAGES = {
    ExitCode.PROMISE_BROKEN: "a required promise is broken or a gate hold rule failed",
    ExitCode.UNDECIDED: "a required promise or a gate rule is undecided, or the run is incomplete",
    ExitCode.ENVIRONMENT_FAILURE: "one or more runs could not finish",
}


def run_command(
    ctx: typer.Context,
    path: PathArg = Path("."),
    case: CaseOpt = None,
    tag: TagOpt = None,
    promise: PromiseOpt = None,
    file: FileOpt = None,
    yes: YesOpt = False,
    output: OutputOpt = None,
    quiet: QuietOpt = False,
    verbose: VerboseOpt = False,
    no_color: NoColorOpt = False,
) -> None:
    """Run cases against the agent, check the charter's promises and store the results.

    Selectors combine: different kinds must all match, values of one kind are
    alternatives. Each run's trace and verdicts go to .covenance/runs/<run-id>/.
    A case with no `mocks:` key runs its real tools, so you are asked to
    confirm first (--yes skips the question; without a terminal it is required).
    Exit 0: every required promise kept. 1: a required promise broken. 2: one
    undecided (too little evidence, or a promise no case tested in a full run).
    4: a run could not finish (unmocked tool, exhausted mock sequence, a limit
    in vow.yaml passed, agent cannot be loaded). Only must and must_never promises set the code.
    """
    printer = apply_shared(ctx, output, quiet, verbose, no_color)
    if not path.is_dir():
        raise UsageError(f"{path} is not a directory")
    selector = CaseSelector(
        cases=tuple(case or ()),
        tags=tuple(tag or ()),
        promises=tuple(promise or ()),
        files=tuple(file or ()),
    )
    printer.info(f"running cases in {path}")

    plan = plan_trial(path, selector, os.environ)
    loaded = load_registry()
    for failure in loaded.failures:
        printer.warning(str(failure))
    # Before the consent question: a bad parameter stops the run without asking.
    for broken in load_project_checks(plan, loaded.registry):
        printer.warning(plan.redactor.text(str(broken)))
    if plan.live_cases:
        _confirm_real_tools(plan, yes, printer)
    summary = execute_trial(plan, datetime.now(UTC), loaded.registry)

    if printer.settings.output is OutputFormat.TABLE:
        _print_report(printer, summary)
    else:
        printer.result(full_data(summary))
    for row in summary.cases:
        if row.status == FAILED:
            printer.error(f"{row.run_id}: {row.detail}")
        elif row.status == AGENT_ERROR:
            printer.warning(f"{row.run_id}: the agent raised ({row.detail})")
        for verdict in row.verdicts:
            if verdict.status is VerdictStatus.BROKEN:
                printer.error(f"{row.run_id}: {verdict.promise}: broken: {verdict.message}")
    for name in summary.level_warnings:
        printer.warning(
            f"{name}: no tool calls were recorded but vow.yaml declares tools; "
            "decorate them with @tool so tool checks can run."
        )
    if summary.cost_warning is not None:
        printer.warning(summary.cost_warning)
    if summary.incomplete and summary.aborted is None:
        printer.warning(
            f"interrupted: {len(summary.cases)} of {summary.runs_planned} runs finished; "
            f"the run is marked incomplete ({summary.directory}/run.yaml)"
        )
    if summary.aborted is not None:
        printer.error(f"agent could not be loaded: {summary.aborted}")
    if summary.exit_code is not ExitCode.OK:
        raise VerdictExit(summary.exit_code, _EXIT_MESSAGES[summary.exit_code])
    printer.info(f"traces in {summary.directory}")


def _print_report(printer: Printer, summary: TrialSummary) -> None:
    """Table report on stdout: broken, then undecided, then the detail tables, then totals."""
    report = build_report(summary)
    if report.incomplete:
        totals = report.totals
        printer.heading(f"INCOMPLETE: {totals.runs_done} of {totals.runs_planned} runs finished")
    sections = (
        ("Broken", report.broken, VerdictStatus.BROKEN),
        ("Undecided", report.undecided, VerdictStatus.UNDECIDED),
    )
    for title, entries, status in sections:
        if entries:
            printer.heading(f"{title} ({len(entries)})")
            printer.records(entry_records(entries, status), _STYLES)
    tables = (
        ("Promises", summary.promise_records()),
        ("Gate", summary.gate_records()),
        ("Runs", summary.to_records()),
    )
    for title, rows in tables:
        if rows:
            printer.heading(title)
            printer.records(rows, _STYLES)
    printer.heading("Totals")
    printer.result(dict(totals_lines(report.totals)))


def _confirm_real_tools(plan: TrialPlan, yes: bool, printer: Printer) -> None:
    """Get consent before cases without `mocks:` run their real tools.

    The question goes to stderr so stdout stays machine-readable. Without a
    terminal there is nobody to ask, so `--yes` is required. Declining or
    refusing raises `UsageError` (exit 3) telling the user to add mocks.
    """
    names = ", ".join(plan.live_cases)
    message = f"No `mocks:` in: {names}. Their tools will run for real."
    fix = "Add a `mocks:` section to those cases (or `flights.search: live` per tool), then re-run."
    if yes:
        printer.warning(message)
        return
    if not _can_ask():
        raise UsageError(f"{message} Cannot ask without a terminal; pass --yes to allow it. {fix}")
    printer.warning(message)
    if not _ask("Run them with real tools anyway?"):
        raise UsageError(f"Cancelled: nothing was run. {fix}")


def _can_ask() -> bool:
    """True when stdin is a terminal a person can answer on."""
    return is_terminal(sys.stdin)


def _ask(question: str) -> bool:
    """Yes/no question on stderr, default no."""
    return typer.confirm(question, default=False, err=True)


def register(group: typer.Typer) -> None:
    """Attach `run` to the `trial` command group."""
    group.command("run", cls=VowCommand)(run_command)
