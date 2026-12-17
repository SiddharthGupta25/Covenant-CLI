"""`vow doctor`: thin CLI wrapper over the doctor checks."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from covenant.cli.help import VowCommand
from covenant.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenant.cli.theme import BROKEN, KEPT, UNDECIDED
from covenant.core.exit_codes import ExitCode, UsageError, VerdictExit
from covenant.services.connect import connect_result
from covenant.services.doctor import Status, exit_code_for, run_checks, to_records
from covenant.services.doctor_checks import build_checks, vow_yaml_problem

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

_STATUS_STYLES = {
    Status.PASS.value: KEPT,
    Status.WARN.value: UNDECIDED,
    Status.FAIL.value: BROKEN,
}


def doctor_command(
    ctx: typer.Context,
    path: PathArg = Path("."),
    connect: ConnectOpt = False,
    output: OutputOpt = None,
    quiet: QuietOpt = False,
    verbose: VerboseOpt = False,
    no_color: NoColorOpt = False,
) -> None:
    """Check Python, project files, schemas, the agent adapter and writable storage."""
    printer = apply_shared(ctx, output, quiet, verbose, no_color)
    if not path.is_dir():
        raise UsageError(f"{path} is not a directory")
    printer.info(f"checking {path}")

    results = run_checks(build_checks(path))
    problem = vow_yaml_problem(path)
    config_error = None
    if connect and problem is None:
        check = connect_result(path)
        results = (*results, check.result)
        config_error = check.config_error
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
