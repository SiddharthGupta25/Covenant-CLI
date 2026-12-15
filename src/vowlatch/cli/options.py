"""Shared option aliases. Apply them to every command and group callback."""

from __future__ import annotations

import sys
from typing import Annotated

import typer

from vowlatch.cli.output import OutputFormat, Printer, Settings

OutputOpt = Annotated[
    OutputFormat | None,
    typer.Option("--output", "-o", help="Result format: table, json or yaml."),
]
QuietOpt = Annotated[bool, typer.Option("--quiet", help="Suppress logs and progress.")]
VerboseOpt = Annotated[bool, typer.Option("--verbose", help="Show extra diagnostics.")]
NoColorOpt = Annotated[bool, typer.Option("--no-color", help="Disable colored output.")]


def apply_shared(
    ctx: typer.Context,
    output: OutputFormat | None,
    quiet: bool,
    verbose: bool,
    no_color: bool,
) -> Printer:
    """Merge shared options into the context, so a later level overrides an earlier one.

    Options may be given on the root, the group or the command; anything left
    unset keeps the value from the outer level.
    """
    parent = ctx.obj if isinstance(ctx.obj, Settings) else Settings()
    settings = Settings(
        output=output or parent.output,
        quiet=quiet or parent.quiet,
        verbose=verbose or parent.verbose,
        no_color=no_color or parent.no_color,
    )
    ctx.obj = settings
    printer = Printer(settings)
    # Only the innermost command shows the banner, once options are fully merged.
    if ctx.invoked_subcommand is None and sys.stderr.isatty():
        printer.banner()
    return printer
