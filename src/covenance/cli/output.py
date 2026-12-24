"""Output helpers: results go to stdout, logs and progress go to stderr."""

from __future__ import annotations

import io
import json
import os
from dataclasses import dataclass
from enum import StrEnum
from itertools import chain
from typing import Any, Literal

from rich.cells import cell_len
from rich.console import Console
from rich.table import Table
from rich.text import Text
from ruamel.yaml import YAML

from covenance import __version__
from covenance.cli.animation import Sleep, play
from covenance.cli.theme import (
    ACCENT,
    BROKEN,
    MUTED,
    UNDECIDED,
    banner,
    banner_frame,
    spinner_frame,
    status_glyph,
    verdict_badge,
)

_BADGE_WIDTH = len("[UNDECIDED]")
_REVEAL_FRAMES = 20
_FRAME_DELAY = 0.025  # seconds; the whole reveal takes about half a second
_SPIN_TICKS = 3  # spinner frames shown per record before it resolves
_SPIN_DELAY = 0.04


def printable(content: str) -> str:
    """Show control and other unprintable characters escaped, keeping newlines."""
    return "".join(c if c == "\n" or c.isprintable() else repr(c)[1:-1] for c in content)


class OutputFormat(StrEnum):
    """Supported result formats."""

    TABLE = "table"
    JSON = "json"
    YAML = "yaml"


@dataclass(frozen=True)
class Settings:
    """Shared option values for one invocation."""

    output: OutputFormat = OutputFormat.TABLE
    quiet: bool = False
    verbose: bool = False
    no_color: bool = False

    @property
    def color_disabled(self) -> bool:
        """True when `--no-color` or the `NO_COLOR` convention asks for plain text."""
        return self.no_color or bool(os.environ.get("NO_COLOR"))


def _records_grid(
    rows: list[dict[str, str]],
    styles: dict[str, str],
    resolved: int,
    tick: int,
    glyphs: bool,
) -> Table:
    """Table of records: the first `resolved` are complete, the next shows a spinner.

    Rows beyond the spinner are not drawn yet. `glyphs` prefixes each status with its icon.
    """
    grid = Table.grid(padding=(0, 3))
    grid.add_column(no_wrap=True)
    grid.add_column(no_wrap=True)
    grid.add_column(overflow="fold")
    for index, row in enumerate(rows[: resolved + 1]):
        name, status, detail, fix = (row[k] for k in ("name", "status", "detail", "fix"))
        if index == resolved:  # still "running": spinner, no verdict yet
            grid.add_row(Text(name, style=MUTED), Text(spinner_frame(tick), style=ACCENT), "")
            continue
        message = Text(detail)
        if fix:
            message.append(f"\nfix: {fix}", style=MUTED)
        style = styles.get(status, "")
        glyph = status_glyph(status) if glyphs else ""
        label = Text(
            f"{glyph} {status}" if glyph else status, style=f"bold {style}" if glyph else style
        )
        grid.add_row(Text(name), label, message)
    return grid


class Printer:
    """Writes results to stdout and diagnostics to stderr."""

    def __init__(self, settings: Settings, sleep: Sleep | None = None) -> None:
        self.settings = settings
        self._sleep = sleep
        no_color = settings.color_disabled
        # `no_color` alone only drops colours; bold and other styles would still be written
        # as escape codes. No colour system means plain text, as `NO_COLOR` users expect.
        system: Literal["auto"] | None = None if no_color else "auto"
        self._out = Console(no_color=no_color, color_system=system, highlight=False)
        self._err = Console(stderr=True, no_color=no_color, color_system=system, highlight=False)

    def _structured(self, data: Any) -> bool:
        """Emit `data` as JSON or YAML when selected. Returns False for table output."""
        fmt = self.settings.output
        if fmt is OutputFormat.JSON:
            self._out.print(json.dumps(data, indent=2, default=str), markup=False, soft_wrap=True)
        elif fmt is OutputFormat.YAML:
            buf = io.StringIO()
            yaml = YAML(typ="safe")
            yaml.default_flow_style = False
            yaml.sort_base_mapping_type_on_output = False  # type: ignore[assignment]
            # A console that is not UTF-8 gets escapes instead of an encoding crash.
            yaml.allow_unicode = self._out.encoding.lower().startswith("utf")
            yaml.dump(json.loads(json.dumps(data, default=str)), buf)
            self._out.print(buf.getvalue().rstrip("\n"), markup=False, soft_wrap=True)
        else:
            return False
        return True

    def result(self, data: dict[str, Any]) -> None:
        """Emit a result on stdout in the selected format."""
        if self._structured(data):
            return
        grid = Table.grid(padding=(0, 3))
        grid.add_column(style=MUTED, no_wrap=True)
        grid.add_column()
        for key, value in data.items():
            grid.add_row(Text(str(key)), Text(str(value)))
        self._out.print(grid)

    def records(
        self,
        rows: list[dict[str, str]],
        styles: dict[str, str] | None = None,
        *,
        animate: bool = False,
    ) -> None:
        """Emit a list of flat records: JSON/YAML as a list, table as one row each.

        `styles` maps a cell value to a Rich style (e.g. a status word to a colour).
        On a colour terminal each status gets a ✔ / ! / ✘ glyph; with `animate` (and not
        `--quiet`) the rows resolve one by one from a spinner to that glyph.
        """
        if self._structured(rows):
            return
        styles = styles or {}
        glyphs = self._out.is_terminal and not self.settings.color_disabled
        if animate and glyphs and not self.settings.quiet:
            self._animate_records(rows, styles)
        else:
            self._out.print(_records_grid(rows, styles, resolved=len(rows), tick=0, glyphs=glyphs))

    def heading(self, title: str) -> None:
        """A section title on stdout, for table output only (callers skip it for JSON/YAML)."""
        self._out.print(Text(f"\n{title}", style="bold"))

    def line(self, content: str, *, style: str = "", indent: int = 0) -> None:
        """One block of untrusted text on stdout, for table output only.

        Markup is not interpreted, control characters other than newlines are
        shown escaped, and so is anything the console cannot encode.
        """
        safe = self._safe(content)
        margin = " " * indent
        text = Text("\n".join(margin + part for part in safe.split("\n")), style=style)
        self._out.print(text, soft_wrap=True)  # never break a command mid-line

    def _safe(self, content: str) -> str:
        """`content` with control characters and what the console cannot encode escaped."""
        encoding = self._out.encoding
        return printable(content).encode(encoding, "backslashreplace").decode(encoding)

    def table(self, rows: list[dict[str, Any]], columns: dict[str, str]) -> None:
        """Emit rows of untrusted data: JSON/YAML as a list, table under column titles.

        `columns` maps a row key to its title. In the table a value that is not
        text is written as JSON (`false`, `null`, `[]`), one row per line: a
        name is never split, so it stays copyable on a narrow terminal.
        """
        if self._structured(rows):
            return
        cells = [list(columns.values())]
        for row in rows:
            values = (row[key] for key in columns)
            texts = (v if isinstance(v, str) else json.dumps(v, default=str) for v in values)
            cells.append([self._safe(text).replace("\n", "\\n") for text in texts])
        widths = [max(map(cell_len, column)) for column in zip(*cells, strict=True)]
        for index, line in enumerate(cells):
            padded = (t + " " * (w - cell_len(t)) for t, w in zip(line, widths, strict=True))
            style = "bold" if index == 0 else ""
            self._out.print(Text("   ".join(padded).rstrip(), style=style), soft_wrap=True)

    def findings(self, rows: list[dict[str, str | int | None]]) -> None:
        """Emit located problems: JSON/YAML as a list (`[]` when clean), table as text blocks.

        A clean table prints nothing on stdout; the caller says so on stderr.
        """
        if self._structured(rows):
            return
        for row in rows:
            where = str(row["file"]) if row["line"] is None else f"{row['file']}:{row['line']}"
            field = f" [{row['field']}]" if row["field"] else ""
            text = Text.assemble((where, f"bold {BROKEN}"), f"{field}: {row['message']}")
            if row["fix"]:
                text.append(f"\n  fix: {row['fix']}", style=MUTED)
            self._out.print(text)

    def _animate_records(self, rows: list[dict[str, str]], styles: dict[str, str]) -> None:
        """Resolve rows top to bottom; the final frame is exactly the static table."""
        spinning = (
            _records_grid(rows, styles, resolved, tick, True)
            for resolved in range(len(rows))
            for tick in range(_SPIN_TICKS)
        )
        final = _records_grid(rows, styles, len(rows), 0, True)
        play(self._out, chain(spinning, [final]), delay=_SPIN_DELAY, sleep=self._sleep)

    def banner(self, *, animate: bool = False) -> None:
        """Startup banner on stderr; only for human-readable, non-quiet runs.

        Shown only when stderr is a terminal. With `animate`, it plays a short reveal,
        but only with colour enabled.
        """
        if self.settings.quiet or self.settings.output is not OutputFormat.TABLE:
            return
        if not self._err.is_terminal:
            return
        if animate and not self.settings.color_disabled:
            self._animate_banner()
        else:
            self._err.print(banner(__version__))
        self._err.print()

    def _animate_banner(self) -> None:
        """Play the reveal on stderr; ends on exactly the static banner."""
        frames = (
            banner_frame(__version__, step / _REVEAL_FRAMES) for step in range(_REVEAL_FRAMES + 1)
        )
        play(self._err, frames, delay=_FRAME_DELAY, sleep=self._sleep)

    def info(self, message: str) -> None:
        """Progress or log line on stderr; suppressed by `--quiet`."""
        if not self.settings.quiet:
            self._err.print(Text.assemble(("› ", MUTED), message))

    def debug(self, message: str) -> None:
        """Extra detail on stderr; shown only with `--verbose`."""
        if self.settings.verbose and not self.settings.quiet:
            self._err.print(Text(f"  {message}", style=MUTED))

    def warning(self, message: str) -> None:
        """Warning on stderr, so stdout stays machine-readable; always shown."""
        self._err.print(Text.assemble(("! warning ", f"bold {UNDECIDED}"), message))

    def error(self, message: str) -> None:
        """Error line on stderr; always shown."""
        self._err.print(Text.assemble(("✘ error ", f"bold {BROKEN}"), message))

    def verdict(self, label: str, verdict: str) -> None:
        """Emit one verdict line on stdout (table mode only; machine formats use `result`)."""
        badge = verdict_badge(verdict, plain=self.settings.color_disabled)
        badge.pad_right(max(0, _BADGE_WIDTH - badge.cell_len))
        self._out.print(Text.assemble(badge, "  ", label))
