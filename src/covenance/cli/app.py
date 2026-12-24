"""Root Typer app `vow` and the process entry point."""

from __future__ import annotations

import os
import sys

import typer

from covenance import __version__
from covenance.cli.config_cmd import register as register_config
from covenance.cli.diff_cmd import register as register_diff
from covenance.cli.doctor_cmd import register as register_doctor
from covenance.cli.draft_cmd import register as register_lint
from covenance.cli.explain_cmd import register as register_explain
from covenance.cli.help import VowGroup
from covenance.cli.init_cmd import register as register_init
from covenance.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenance.cli.output import OutputFormat, Printer, Settings
from covenance.cli.pin_cmd import register as register_pin
from covenance.cli.theme import TAGLINE
from covenance.cli.trial_cmd import register as register_trial
from covenance.cli.tui_cmd import register as register_tui
from covenance.core.exit_codes import ExitCode, VowError

_PARSER_USAGE_STATUS = 2

GROUPS: dict[str, str] = {
    "draft": "Draft: write and lint charters and cases.",
    "probe": "Probe: explore how an agent behaves.",
    "pin": "Pin: save reference behaviour.",
    "trial": "Trial: run cases against an agent.",
    "stamp": "Stamp: record signed results.",
    "watch": "Watch: monitor an agent over time.",
    "mend": "Mend: fix broken promises.",
    "config": "Config: inspect the resolved settings.",
}

app = typer.Typer(
    name="vow",
    help=TAGLINE,
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
    cls=VowGroup,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"vow {__version__}")
        raise typer.Exit()


@app.callback()
def root(
    ctx: typer.Context,
    output: OutputOpt = None,
    quiet: QuietOpt = False,
    verbose: VerboseOpt = False,
    no_color: NoColorOpt = False,
    version: bool = typer.Option(
        False, "--version", callback=_version_callback, is_eager=True, help="Show version."
    ),
) -> None:
    """Shared options for every command."""
    del version
    ctx.obj = Settings(output=OutputFormat.TABLE)
    apply_shared(ctx, output, quiet, verbose, no_color)


def _make_group(name: str, help_text: str) -> typer.Typer:
    group = typer.Typer(name=name, help=help_text, no_args_is_help=True, cls=VowGroup)

    @group.callback()
    def group_callback(
        ctx: typer.Context,
        output: OutputOpt = None,
        quiet: QuietOpt = False,
        verbose: VerboseOpt = False,
        no_color: NoColorOpt = False,
    ) -> None:
        apply_shared(ctx, output, quiet, verbose, no_color)

    group_callback.__doc__ = help_text
    return group


for _name, _help in GROUPS.items():
    _group = _make_group(_name, _help)
    if _name == "config":
        register_config(_group)
    if _name == "draft":
        register_lint(_group)
    if _name == "pin":
        register_pin(_group)
    if _name == "trial":
        register_trial(_group)
        register_diff(_group)
    app.add_typer(_group, name=_name)

register_init(app)
register_doctor(app)
register_explain(app)
register_tui(app)


def _command_line() -> list[str]:
    """The process arguments, with a leading `~` expanded on Windows.

    Passing them to the parser explicitly stops it expanding `*` itself on
    Windows, which turned `--file "cases/*"` into backslash paths that match no
    case. Its `~` expansion is kept, as Windows shells do not do it.
    """
    args = sys.argv[1:]
    if sys.platform != "win32":
        return args
    return [os.path.expanduser(a) if a == "~" or a.startswith(("~/", "~\\")) else a for a in args]


def run(argv: list[str] | None = None) -> int:
    """Run the CLI and translate every error into a documented exit code.

    Commands must signal outcomes by raising `VowError` subclasses, never
    `typer.Exit(n)`: the parser reports usage errors as exit status 2, which
    is remapped here to 3, so a bare 2 from a command would be misread.
    """
    # The command's own printer is out of reach here, so honour `--no-color` from the arguments.
    args = _command_line() if argv is None else argv
    printer = Printer(Settings(no_color="--no-color" in args))
    try:
        app(args=args)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else int(ExitCode.ENVIRONMENT_FAILURE)
        return int(ExitCode.USAGE_ERROR) if code == _PARSER_USAGE_STATUS else code
    except VowError as exc:
        printer.error(str(exc))
        return int(exc.exit_code)
    return int(ExitCode.OK)


def main() -> None:
    """Console-script entry point."""
    sys.exit(run())
