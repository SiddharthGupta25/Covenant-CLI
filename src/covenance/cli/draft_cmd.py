"""`vow draft lint`: thin CLI wrapper over the lint service."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from covenance.cli.help import VowCommand
from covenance.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenance.core.exit_codes import ExitCode, UsageError, VerdictExit
from covenance.services.lint import lint_project

PathArg = Annotated[
    Path,
    typer.Argument(help="Project directory to lint. Defaults to the current one."),
]


LoadChecksOpt = Annotated[
    bool,
    typer.Option(
        "--load-checks",
        help="Import the project's own checks (runs their code) and validate their parameters.",
    ),
]


def lint_command(
    ctx: typer.Context,
    path: PathArg = Path("."),
    load_checks: LoadChecksOpt = False,
    output: OutputOpt = None,
    quiet: QuietOpt = False,
    verbose: VerboseOpt = False,
    no_color: NoColorOpt = False,
) -> None:
    """Check vow.yaml, the charter, the gate and every case against their schemas."""
    printer = apply_shared(ctx, output, quiet, verbose, no_color)
    if not path.is_dir():
        raise UsageError(f"{path} is not a directory")
    printer.info(f"linting {path}")

    report = lint_project(path, load_checks=load_checks)
    printer.findings(report.to_records())
    for warning in report.warnings:
        printer.warning(warning.render())

    if not report.clean:
        count = len(report.findings)
        raise VerdictExit(ExitCode.USAGE_ERROR, f"{count} lint error{'s' if count != 1 else ''}")
    printer.info("no problems found")


def register(group: typer.Typer) -> None:
    """Attach `lint` to the `draft` command group."""
    group.command("lint", cls=VowCommand)(lint_command)
