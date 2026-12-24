"""`vow pin save`: thin CLI wrapper over the pin service."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from covenance.cli.help import VowCommand
from covenance.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenance.cli.output import OutputFormat, Printer
from covenance.core.exit_codes import UsageError
from covenance.core.pin import Pin
from covenance.services.pin import pin_run
from covenance.services.pin_store import pin_dir

NameArg = Annotated[str, typer.Argument(help="Name of the pin, such as first-good.")]
PathArg = Annotated[Path, typer.Argument(help="Project directory. Defaults to the current one.")]
RunOpt = Annotated[
    str | None,
    typer.Option("--run", help="Pin this stored run instead of the latest one."),
]
NoteOpt = Annotated[str, typer.Option("--note", help="A note to keep with the pin.")]


def save_command(
    ctx: typer.Context,
    name: NameArg,
    path: PathArg = Path("."),
    run: RunOpt = None,
    note: NoteOpt = "",
    output: OutputOpt = None,
    quiet: QuietOpt = False,
    verbose: VerboseOpt = False,
    no_color: NoColorOpt = False,
) -> None:
    """Save a finished trial run as a pin to compare later runs with.

    Copies the run's traces and verdicts to .covenance/pins/<name>/. A pin is
    never changed, and it stays on this machine: it is not in Git.
    Exit 0: saved, even if promises were broken (with a warning). 3: a bad or
    taken name, or no complete run to pin.
    """
    printer = apply_shared(ctx, output, quiet, verbose, no_color)
    if not path.is_dir():
        raise UsageError(f"{path} is not a directory")
    pin = pin_run(path, name, datetime.now(UTC), run_id=run, note=note)
    _print_pin(printer, pin, pin_dir(path, pin.name))


def _print_pin(printer: Printer, pin: Pin, folder: Path) -> None:
    results = pin.results
    if results.broken:
        printer.warning(
            f"This run has {results.broken} broken verdict(s); the pin records them as they are."
        )
    if printer.settings.output is not OutputFormat.TABLE:
        printer.result(pin.model_dump(mode="json"))
    else:
        versions = pin.versions
        printer.result(
            {
                "pin": pin.name,
                "run": pin.run_id,
                "case runs": results.cases,
                "verdicts": f"{results.kept} kept, {results.broken} broken, "
                f"{results.undecided} undecided",
                "connection level": pin.connection_level,
                "versions": f"agent {versions.agent}, model {versions.model}, "
                f"prompt {versions.prompt}",
            }
        )
    printer.info(f"saved in {folder.as_posix()} (local only, not in Git)")


def register(group: typer.Typer) -> None:
    """Attach `save` to the `pin` command group."""
    group.command("save", cls=VowCommand)(save_command)
