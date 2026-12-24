"""`vow trial diff`: thin CLI wrapper over the diff service."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

import typer

from covenance.cli.help import VowCommand
from covenance.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenance.cli.output import OutputFormat, Printer
from covenance.cli.theme import BROKEN, KEPT, UNDECIDED
from covenance.core.compare import CaseComparison, Label, PromiseChange
from covenance.core.exit_codes import ExitCode, UsageError, VerdictExit
from covenance.services.diff import DiffReport, diff_run
from covenance.services.trial_verdicts import REQUIRED_KINDS

AgainstOpt = Annotated[str, typer.Option("--against", help="Name of the pin to compare with.")]
PathArg = Annotated[Path, typer.Argument(help="Project directory. Defaults to the current one.")]
RunOpt = Annotated[
    str | None,
    typer.Option("--run", help="Compare this stored run instead of the latest one."),
]

_STYLES: dict[str, str] = {
    Label.BROKEN: BROKEN,
    Label.BROKEN_UNDECIDED: UNDECIDED,
    Label.STILL_BROKEN: BROKEN,
    Label.UNCONFIRMED: UNDECIDED,
    Label.STILL_UNDECIDED: UNDECIDED,
    Label.FIXED: KEPT,
    Label.NOW_KEPT: KEPT,
}
_EXIT_MEANINGS = {
    ExitCode.OK: "nothing required got worse",
    ExitCode.PROMISE_BROKEN: "a required promise is newly broken",
    ExitCode.UNDECIDED: "a required promise went from kept to undecided",
}


def diff_command(
    ctx: typer.Context,
    against: AgainstOpt,
    path: PathArg = Path("."),
    run: RunOpt = None,
    output: OutputOpt = None,
    quiet: QuietOpt = False,
    verbose: VerboseOpt = False,
    no_color: NoColorOpt = False,
) -> None:
    """Compare a finished trial run with a pin, case by case, worst first.

    Run `vow trial run` first: this reads stored results and never calls the
    agent. Exit 0: nothing required got worse (a promise already broken in the
    pin does not count). 1: a required promise is newly broken. 2: one went from
    kept to undecided. 3: no such pin, or no complete run to compare.
    """
    printer = apply_shared(ctx, output, quiet, verbose, no_color)
    if not path.is_dir():
        raise UsageError(f"{path} is not a directory")
    report = diff_run(path, against, run_id=run)

    if printer.settings.output is OutputFormat.TABLE:
        _print_table(printer, report)
    else:
        printer.result(_full_data(report))
    left_out = sum(case.label is Label.NOT_COMPARED for case in report.cases)
    if left_out:
        printer.warning(f"{left_out} case(s) not compared: the run left them out.")
    if report.exit_code is not ExitCode.OK:
        raise VerdictExit(report.exit_code, _EXIT_MEANINGS[report.exit_code])


def _full_data(report: DiffReport) -> dict[str, Any]:
    return {
        "pin": report.pin.name,
        "pin_run": report.pin.run_id,
        "run": report.run_id,
        "exit_code": int(report.exit_code),
        "exit_meaning": _EXIT_MEANINGS[report.exit_code],
        "changes": asdict(report.changes),
        "cases": [asdict(case) for case in report.worst_first()],
    }


def _print_table(printer: Printer, report: DiffReport) -> None:
    printer.line(f"pin {report.pin.name} (run {report.pin.run_id}) -> run {report.run_id}")
    changes = report.changes
    if changes.any:
        printer.heading("Changed since the pin")
        if changes.charter:
            printer.line("charter")
        if changes.tools:
            printer.line("declared tools")
        if changes.cases:
            printer.line(f"cases edited: {', '.join(changes.cases)}")
        for version in changes.versions:
            printer.line(f"{version.name} version: {version.before} -> {version.after}")
    printer.heading("Cases")
    printer.records([_record(case) for case in report.worst_first()], _STYLES)
    counts = Counter(case.label for case in report.cases)
    printer.heading("Totals")
    printer.result({label.value: counts[label] for label in Label if counts[label]})
    printer.line(f"\nExit {int(report.exit_code)}: {_EXIT_MEANINGS[report.exit_code]}")


def _record(case: CaseComparison) -> dict[str, str]:
    moved = [_describe(c, case.case) for c in case.changes if c.label is not Label.UNCHANGED]
    return {"name": case.case, "status": case.label.value, "detail": "\n".join(moved), "fix": ""}


def _describe(change: PromiseChange, case: str) -> str:
    """Such as `refund-limit: kept -> broken`, naming the row and a non-required kind."""
    row = "" if change.case_run == case else f"{change.case_run} "
    kind = "" if change.kind in REQUIRED_KINDS else f" ({change.kind})"
    before = change.before.value if change.before else "none"
    after = change.after.value if change.after else "none"
    return f"{row}{change.promise}: {before} -> {after}{kind}"


def register(group: typer.Typer) -> None:
    """Attach `diff` to the `trial` command group."""
    group.command("diff", cls=VowCommand)(diff_command)
