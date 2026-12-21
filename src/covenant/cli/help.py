"""Custom help screens: wordmark, workflow-ordered commands, aligned columns."""

from __future__ import annotations

from typing import Any

from rich.console import Console, Group, RenderableType
from rich.padding import Padding
from rich.table import Table
from rich.text import Text
from typer.core import TyperCommand, TyperGroup

from covenant import __version__
from covenant.cli.theme import ACCENT, MUTED, boxed, logo_header

_INDENT = 2


def _columns(rows: list[tuple[str, str]]) -> Table:
    table = Table.grid(padding=(0, 3))
    table.add_column(style=ACCENT, no_wrap=True)
    table.add_column()
    for left, right in rows:
        table.add_row(Text(left), Text(right))
    return table


def _section(title: str, body: RenderableType) -> RenderableType:
    return Group(Text(title, style=f"bold {MUTED}"), Padding(body, (0, 0, 0, _INDENT)))


def _metavar(param: Any, ctx: Any) -> str:
    """Value placeholder: explicit metavar, else Typer's own type description."""
    if getattr(param, "metavar", None):
        return str(param.metavar)
    described = str(param.display_type(ctx))
    return described if described.startswith(("<", "[")) else f"<{described}>"


def _is_argument(param: Any) -> bool:
    return bool(param.param_type_name == "argument")


def _argument_label(param: Any) -> str:
    """`<name>` for a required argument, `[name]` for an optional one."""
    name = str(param.name).replace("_", "-")
    return f"<{name}>" if param.required else f"[{name}]"


def _argument_rows(command: Any, ctx: Any) -> list[tuple[str, str]]:
    return [
        (_argument_label(p), getattr(p, "help", None) or "")
        for p in command.get_params(ctx)
        if _is_argument(p)
    ]


def _option_rows(command: Any, ctx: Any) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for param in command.get_params(ctx):
        names = getattr(param, "opts", None)
        if not names or _is_argument(param) or getattr(param, "hidden", False):
            continue
        label = ", ".join(sorted(names, key=len))
        if not getattr(param, "is_flag", False):
            label = f"{label} {_metavar(param, ctx)}"
        rows.append((label, param.help or ""))
    return rows


def render_help(command: Any, ctx: Any, console: Console | None = None) -> None:
    """Print help for a command or group to stdout."""
    console = console or Console(highlight=False)
    is_root = ctx.parent is None
    parts: list[RenderableType] = []
    if is_root:
        parts.append(boxed(logo_header(f"v{__version__}")))
    parts.append(Text(""))
    if command.help:
        parts += [Text(command.help.strip().splitlines()[0]), Text("")]

    arguments = _argument_rows(command, ctx)
    usage = ctx.command_path + (" <command>" if hasattr(command, "list_commands") else "")
    usage = " ".join([usage, *(label for label, _ in arguments)])
    parts.append(_section("Usage", Text(f"{usage} [options]", style=ACCENT)))

    if hasattr(command, "list_commands"):
        rows = []
        for name in command.list_commands(ctx):
            sub = command.get_command(ctx, name)
            if sub is not None and not sub.hidden:
                rows.append((name, (sub.help or "").strip().splitlines()[0] if sub.help else ""))
        if rows:
            parts += [Text(""), _section("Commands", _columns(rows))]

    if arguments:
        parts += [Text(""), _section("Arguments", _columns(arguments))]

    parts += [Text(""), _section("Options", _columns(_option_rows(command, ctx)))]
    console.print(Group(*parts))


class _VowHelpMixin:
    """Replaces Typer's boxed help with the Covenant layout."""

    def format_help(self, ctx: Any, formatter: Any) -> None:
        del formatter
        render_help(self, ctx)


class VowGroup(_VowHelpMixin, TyperGroup):
    """Command group with Covenant help."""


class VowCommand(_VowHelpMixin, TyperCommand):
    """Leaf command with Covenant help. Pass as `cls=VowCommand`."""
