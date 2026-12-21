"""The result screen. Import only after checking that Textual is installed."""

from __future__ import annotations

import asyncio
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from covenant.cli.tui import art
from covenant.cli.tui.commands import Command
from covenant.cli.tui.results import build_report, render


class ResultScreen(Screen[None]):
    """Runs one command off the UI loop and shows its report. Esc goes home.

    Leaving before the command finishes drops its result: the worker belongs to
    this screen and is cancelled with it. The thread itself runs to the end.
    """

    BINDINGS = [Binding("escape", "dismiss", "home")]

    def __init__(self, command: Command, root: Path) -> None:
        super().__init__()
        self._command = command
        self._root = root

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="result"):
            yield Static(Text(f"running {self._command.name} ..."), id="report")
        yield Static(art.result_footer(), id="keys")

    def on_mount(self) -> None:
        self.query_one("#result", VerticalScroll).focus()
        self._load()

    @work
    async def _load(self) -> None:
        report = await asyncio.to_thread(build_report, self._command, self._root)
        self.query_one("#report", Static).update(render(report))
