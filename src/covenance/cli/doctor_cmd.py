"""`vow doctor`: thin CLI wrapper over the doctor checks."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from covenance.cli.help import VowCommand
from covenance.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenance.cli.theme import BROKEN, KEPT, UNDECIDED
from covenance.core.exit_codes import ExitCode, UsageError, VerdictExit
from covenance.core.trace import Trace
from covenance.services.connect import connect_result
from covenance.services.doctor import Status, exit_code_for, run_checks, to_records
from covenance.services.doctor_checks import build_checks, vow_yaml_problem

PathArg = Annotated[
    Path,
    typer.Argument(help="Project directory to check. Defaults to the current one."),
]
ConnectOpt = Annotated[
    bool,
    typer.Option(
        "--connect", help="Send one test turn to the agent (Python adapter only for now)."
    ),
]

TraceOutOpt = Annotated[
    Path | None,
    typer.Option(
        "--trace-out",
        help=(
            "With --connect, save the test turn's trace to FILE as JSON Lines (.jsonl): "
            "one step per line with a UTC timestamp, then a summary line."
        ),
        dir_okay=False,
    ),
]


def _write_trace(target: Path, trace: Trace) -> None:
    """Write `trace` as JSONL; an unwritable path is a usage error, not a traceback."""
    try:
        target.write_text(trace.to_jsonl(), encoding="utf-8", newline="\n")
    except OSError as exc:
        raise UsageError(f"Cannot write trace to {target}: {exc.strerror or exc}") from exc


_STATUS_STYLES = {
    Status.PASS.value: KEPT,
    Status.WARN.value: UNDECIDED,
    Status.FAIL.value: BROKEN,
}


def doctor_command(
    ctx: typer.Context,
    path: PathArg = Path("."),
    connect: ConnectOpt = False,
    trace_out: TraceOutOpt = None,
    output: OutputOpt = None,
    quiet: QuietOpt = False,
    verbose: VerboseOpt = False,
    no_color: NoColorOpt = False,
) -> None:
    """Check the project and agent; --connect --trace-out FILE saves the trace as JSONL.

    Checks Python, project files, schemas, the agent adapter and writable storage.
    With --connect it also sends one test turn to the agent. Add --trace-out FILE to
    save that turn's trace as a JSON Lines (.jsonl) file: one step per line with its
    UTC timestamp, then a final summary line with errors, usage and the start time.
    """
    printer = apply_shared(ctx, output, quiet, verbose, no_color)
    if not path.is_dir():
        raise UsageError(f"{path} is not a directory")
    printer.info(f"checking {path}")

    results = run_checks(build_checks(path))
    problem = vow_yaml_problem(path)
    config_error = None
    if trace_out is not None and not connect:
        raise UsageError("--trace-out needs --connect.")
    if connect and problem is None:
        check = connect_result(path)
        results = (*results, check.result)
        config_error = check.config_error
        if trace_out is not None and check.trace is not None:
            _write_trace(trace_out, check.trace)
            printer.info(f"trace written to {trace_out}")
    printer.records(to_records(results), _STATUS_STYLES, animate=True)

    if problem is not None:
        raise UsageError(problem)
    if config_error is not None:
        raise config_error  # bad config is exit 3, not an environment failure
    if exit_code_for(results) is not ExitCode.OK:
        raise VerdictExit(ExitCode.ENVIRONMENT_FAILURE, "one or more checks failed")


def register(app: typer.Typer) -> None:
    """Attach `doctor` to the root app."""
    app.command("doctor", cls=VowCommand)(doctor_command)
