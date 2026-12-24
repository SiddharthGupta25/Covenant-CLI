"""`vow init`: thin CLI wrapper over the init service."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer

from covenance.cli.help import VowCommand
from covenance.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenance.cli.output import OutputFormat
from covenance.services.init_plan import Action, EntryKind, PlanEntry
from covenance.services.init_writer import init_project

PathArg = Annotated[
    Path,
    typer.Argument(help="Project directory (created if missing). Defaults to the current one."),
]


def entry_label(entry: PlanEntry, root: Path) -> str:
    """The path as `vow init` lists it: relative to `root`, directories ending in `/`."""
    rel = Path(entry.path).relative_to(root).as_posix()
    return f"{rel}/" if entry.kind is EntryKind.DIR else rel


def build_result(entries: tuple[PlanEntry, ...], root: Path, as_table: bool) -> dict[str, Any]:
    """Shape init results: a path -> action map for tables, created/skipped lists otherwise."""
    if as_table:
        return {entry_label(e, root): e.action.value for e in entries}
    return {
        "root": str(root),
        "created": [entry_label(e, root) for e in entries if e.action is Action.CREATE],
        "skipped": [entry_label(e, root) for e in entries if e.action is Action.SKIP],
    }


def init_command(
    ctx: typer.Context,
    path: PathArg = Path("."),
    output: OutputOpt = None,
    quiet: QuietOpt = False,
    verbose: VerboseOpt = False,
    no_color: NoColorOpt = False,
) -> None:
    """Set up a project. Running it again changes nothing."""
    # The animated banner is a one-off welcome for a project that has not been initialised.
    first_init = not (path / "vow.yaml").exists()
    printer = apply_shared(ctx, output, quiet, verbose, no_color, animate_banner=first_init)
    printer.info(f"initialising {path}")
    entries = init_project(path)
    as_table = printer.settings.output is OutputFormat.TABLE
    printer.result(build_result(entries, path, as_table))


def register(app: typer.Typer) -> None:
    """Attach `init` to the root app."""
    app.command("init", cls=VowCommand)(init_command)
