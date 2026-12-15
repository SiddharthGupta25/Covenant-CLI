"""Output helpers: results go to stdout, logs and progress go to stderr."""

from __future__ import annotations

import io
import json
import os
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from rich.console import Console
from rich.table import Table
from rich.text import Text
from ruamel.yaml import YAML

from vowlatch import __version__
from vowlatch.cli.theme import BROKEN, MUTED, banner, verdict_badge

_BADGE_WIDTH = len("[UNDECIDED]")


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


class Printer:
    """Writes results to stdout and diagnostics to stderr."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        no_color = settings.color_disabled
        self._out = Console(no_color=no_color, highlight=False)
        self._err = Console(stderr=True, no_color=no_color, highlight=False)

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

    def records(self, rows: list[dict[str, str]], styles: dict[str, str] | None = None) -> None:
        """Emit a list of flat records: JSON/YAML as a list, table as one row each.

        `styles` maps a cell value to a Rich style (e.g. a status word to a colour).
        """
        if self._structured(rows):
            return
        styles = styles or {}
        grid = Table.grid(padding=(0, 3))
        grid.add_column(no_wrap=True)
        grid.add_column(no_wrap=True)
        grid.add_column(overflow="fold")
        for row in rows:
            name, status, detail, fix = (row[k] for k in ("name", "status", "detail", "fix"))
            message = Text(detail)
            if fix:
                message.append(f"\nfix: {fix}", style=MUTED)
            grid.add_row(Text(name), Text(status, style=styles.get(status, "")), message)
        self._out.print(grid)

    def banner(self) -> None:
        """Startup banner on stderr; only for human-readable, non-quiet runs."""
        if self.settings.quiet or self.settings.output is not OutputFormat.TABLE:
            return
        self._err.print(banner(__version__))
        self._err.print()

    def info(self, message: str) -> None:
        """Progress or log line on stderr; suppressed by `--quiet`."""
        if not self.settings.quiet:
            self._err.print(Text.assemble(("› ", MUTED), message))

    def debug(self, message: str) -> None:
        """Extra detail on stderr; shown only with `--verbose`."""
        if self.settings.verbose and not self.settings.quiet:
            self._err.print(Text(f"  {message}", style=MUTED))

    def error(self, message: str) -> None:
        """Error line on stderr; always shown."""
        self._err.print(Text.assemble(("✘ error ", f"bold {BROKEN}"), message))

    def verdict(self, label: str, verdict: str) -> None:
        """Emit one verdict line on stdout (table mode only; machine formats use `result`)."""
        badge = verdict_badge(verdict, plain=self.settings.color_disabled)
        badge.pad_right(max(0, _BADGE_WIDTH - badge.cell_len))
        self._out.print(Text.assemble(badge, "  ", label))
