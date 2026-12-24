"""`vow config show`: thin CLI wrapper over the config service."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import typer

from covenance.cli.help import VowCommand
from covenance.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenance.core.exit_codes import UsageError
from covenance.services.config_show import show_config
from covenance.services.settings import closest_variable, unknown_variables

PathArg = Annotated[Path, typer.Argument(help="Project directory. Defaults to the current one.")]

_COLUMNS = {"setting": "Setting", "value": "Value", "source": "Source", "note": "Note"}


def show_command(
    ctx: typer.Context,
    path: PathArg = Path("."),
    output: OutputOpt = None,
    quiet: QuietOpt = False,
    verbose: VerboseOpt = False,
    no_color: NoColorOpt = False,
) -> None:
    """Show every setting and where its value came from, with secrets masked.

    The source is `default`, `vow.yaml` or `env COVENANCE_...`. A setting that no
    command reads is noted `not used yet`. A `COVENANCE_*` variable that names no
    setting is warned about on stderr. Reads vow.yaml
    only; no project code is imported and nothing is written.
    Exit 0: shown. 3: no vow.yaml, or an invalid file or environment value.
    """
    printer = apply_shared(ctx, output, quiet, verbose, no_color)
    if not path.is_dir():
        raise UsageError(f"{path} is not a directory")
    rows = show_config(path, os.environ)
    for name in unknown_variables(os.environ):
        meant = closest_variable(name)
        hint = "" if meant is None else f" Did you mean {meant}?"
        printer.warning(f"{name} is not a setting, so it has no effect.{hint}")
    printer.table(rows, _COLUMNS)


def register(group: typer.Typer) -> None:
    """Attach `show` to the `config` command group."""
    group.command("show", cls=VowCommand)(show_command)
