"""`vow explain`: thin CLI wrapper over the explain service.

The table shows text taken from the agent's replies and tool results, so every
line goes through `Printer.line`, which keeps escape codes out of the terminal.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated, Any

import typer

from covenance.cli.help import VowCommand
from covenance.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenance.cli.output import OutputFormat, Printer
from covenance.cli.theme import BROKEN, KEPT, MUTED, UNDECIDED
from covenance.core.exit_codes import UsageError
from covenance.core.trace import MessageStep, TraceStep
from covenance.core.verdict import VerdictStatus
from covenance.services.explain import ExplainedRun, Explanation, explain_promise
from covenance.services.explain_report import explanation_data

PromiseArg = Annotated[str, typer.Argument(help="Id of the promise in charter.yaml.")]
PathArg = Annotated[Path, typer.Argument(help="Project directory. Defaults to the current one.")]
RunOpt = Annotated[
    str | None,
    typer.Option("--run", help="Explain this stored run instead of the latest one."),
]
CaseOpt = Annotated[
    str | None,
    typer.Option("--case", help="Only this case, or one for_each row such as refund--2."),
]
ContextOpt = Annotated[
    int | None,
    typer.Option(
        "--context-steps",
        help="Steps shown before the deciding one (default: explain.context_steps, 3).",
    ),
]

_STYLES = {
    VerdictStatus.KEPT: KEPT,
    VerdictStatus.BROKEN: BROKEN,
    VerdictStatus.UNDECIDED: UNDECIDED,
}


def explain_command(
    ctx: typer.Context,
    promise_id: PromiseArg,
    path: PathArg = Path("."),
    run: RunOpt = None,
    case: CaseOpt = None,
    context_steps: ContextOpt = None,
    output: OutputOpt = None,
    quiet: QuietOpt = False,
    verbose: VerboseOpt = False,
    no_color: NoColorOpt = False,
) -> None:
    """Show why a promise was kept, broken or undecided in a stored run.

    Reads charter.yaml, vow.yaml and .covenance/runs/ only; the agent is never
    called. Shows every broken case run of the promise, else every undecided
    one, else the kept ones. If the latest run did not test the promise, the
    newest run that did is used.
    Exit 0: something was explained, whatever the verdict. 3: unknown promise,
    case or run, no stored runs, or an invalid file.
    """
    printer = apply_shared(ctx, output, quiet, verbose, no_color)
    if not path.is_dir():
        raise UsageError(f"{path} is not a directory")
    explanation = explain_promise(
        path, promise_id, run, case, env=os.environ, context_steps=context_steps
    )
    if printer.settings.output is OutputFormat.TABLE:
        _print_explanation(printer, explanation, run, case)
    else:
        printer.result(explanation_data(explanation))


def _print_explanation(
    printer: Printer, explanation: Explanation, run_id: str | None, case_id: str | None
) -> None:
    promise, run, status = explanation.promise, explanation.run, explanation.status
    printer.line(f"Promise {promise.id} ({promise.kind})", style="bold")
    printer.line(promise.text, indent=2)
    if run is None or status is None:
        where = "any stored run" if run_id is None else f"run {run_id}"
        which = "" if case_id is None else f" for case {case_id}"
        printer.line(f"Not tested{which}: there is no verdict for this promise in {where}.")
        return
    printer.line(f"Status: {status.value}", style=f"bold {_STYLES[status]}")
    printer.line(f"Run: {run.run_id}")
    if run.incomplete:
        printer.line("This run is INCOMPLETE: not every planned case finished.", style=UNDECIDED)
    if explanation.fell_back:
        printer.line("Newer runs did not test this, so an older run is shown.", style=MUTED)
    for explained in explanation.case_runs:
        _print_case_run(printer, explained)


def _print_case_run(printer: Printer, explained: ExplainedRun) -> None:
    verdict, evidence = explained.verdict, explained.evidence
    printer.line("")
    printer.line(f"Case {explained.case_run} (level {explained.connection_level})", style="bold")
    printer.line(
        f"{verdict.status.value.upper()}: {verdict.message}",
        style=_STYLES[verdict.status],
        indent=2,
    )
    printer.line(f"Check: {verdict.check} {_compact(verdict.inputs)}", style=MUTED, indent=2)

    printer.line("Input", indent=2)
    for text in evidence.inputs or ("(no user message was recorded)",):
        printer.line(text, indent=4)

    if not evidence.steps:
        printer.line("No single step decided this verdict.", indent=2)
    else:
        printer.line(f"Steps (step {verdict.step} decided the verdict)", indent=2)
        for step in evidence.steps:
            marker = ">" if step.step == verdict.step else " "
            printer.line(f"{marker} {step.step}. {_describe(step)}", indent=2)

    if evidence.errors:
        printer.line("Errors during the run", indent=2)
        for error in evidence.errors:
            turn = "" if error.turn is None else f"turn {error.turn}: "
            printer.line(f"{turn}{error.kind}: {error.message}", indent=4)

    printer.line(f"Rerun: {explained.rerun.command}", indent=2)
    if explained.rerun.every_row:
        printer.line("This reruns every for_each row of the case.", style=MUTED, indent=2)


def _compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _describe(step: TraceStep) -> str:
    if isinstance(step, MessageStep):
        return f"{step.role}: {step.content}"
    mocked = " (mocked)" if step.mocked else ""
    call = f"tool {step.tool}{mocked} {_compact(step.args)}"
    if step.error is not None:
        return f"{call} -> {step.error.kind}: {step.error.message}"
    return f"{call} -> {_compact(step.result)}"


def register(app: typer.Typer) -> None:
    """Attach `explain` to the root app."""
    app.command("explain", cls=VowCommand)(explain_command)
