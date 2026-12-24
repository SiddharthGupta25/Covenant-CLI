"""`vow tui`: open the full-screen shell. Textual is imported only when it runs."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated

import typer

from covenance.cli.help import VowCommand
from covenance.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenance.cli.output import OutputFormat
from covenance.cli.terminal import is_terminal
from covenance.cli.tui.status import load_home_status
from covenance.core.exit_codes import ExitCode, UsageError, VerdictExit

PathArg = Annotated[Path, typer.Argument(help="Project folder.")]

_INSTALL_HINT = "The TUI needs Textual. In a source checkout, run: uv sync --extra tui"


def _has_terminal() -> bool:
    """True when the screen can be drawn and keys read; Textual writes to stderr."""
    return all(is_terminal(stream) for stream in (sys.stdin, sys.stdout, sys.stderr))


def tui_command(
    ctx: typer.Context,
    path: PathArg = Path("."),
    output: OutputOpt = None,
    quiet: QuietOpt = False,
    verbose: VerboseOpt = False,
    no_color: NoColorOpt = False,
) -> None:
    """Open the full-screen home screen (needs the tui extra and a terminal)."""
    del quiet
    # Always quiet: the home screen has its own logo, so no startup banner.
    apply_shared(ctx, output, True, verbose, no_color)
    settings = ctx.obj
    if settings.output is not OutputFormat.TABLE:
        raise UsageError("`vow tui` is interactive; it has no json or yaml output.")
    if not path.is_dir():
        raise UsageError(f"{path} is not a directory")
    try:
        from covenance.cli.tui.app import VowApp
    except ModuleNotFoundError as exc:
        if exc.name is None or exc.name.partition(".")[0] != "textual":
            raise
        raise UsageError(_INSTALL_HINT) from exc
    if not _has_terminal():
        raise UsageError("`vow tui` needs an interactive terminal.")

    app = VowApp(load_home_status(path), root=path, no_color=settings.color_disabled)
    app.run()
    if app.return_code:
        raise VerdictExit(ExitCode.ENVIRONMENT_FAILURE, "the TUI stopped with an error")


def register(app: typer.Typer) -> None:
    """Attach `tui` to the root app."""
    app.command("tui", cls=VowCommand)(tui_command)
