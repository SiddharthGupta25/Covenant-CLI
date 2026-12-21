"""The confirmation and result screens. Import only after checking Textual is installed."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from covenant.cli.output import printable
from covenant.cli.tui import art
from covenant.cli.tui.commands import Command
from covenant.cli.tui.results import Report, build_report, render

Load = Callable[[], Awaitable[Report]]


def local_report(command: Command, root: Path) -> Load:
    """A loader that builds `command`'s report in a thread."""

    async def load() -> Report:
        return await asyncio.to_thread(build_report, command, root)

    return load


class ConfirmScreen(Screen[bool]):
    """Asks before doing something. Only `y` agrees, so a second Enter never does."""

    BINDINGS = [
        Binding("y", "dismiss(True)", "yes"),
        Binding("n,escape", "dismiss(False)", "no"),
    ]

    def __init__(self, question: str) -> None:
        super().__init__()
        self._question = question

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="result"):
            yield Static(Text(printable(self._question)), id="report")
        yield Static(art.confirm_footer(), id="keys")


class ResultScreen(Screen[None]):
    """Runs one command off the UI loop and shows its report. Esc goes home.

    Leaving before the command finishes drops its result: the worker belongs to
    this screen and is cancelled with it. A thread still runs to the end; a
    process is stopped.
    """

    BINDINGS = [Binding("escape", "dismiss", "home")]

    def __init__(self, name: str, load: Load) -> None:
        super().__init__()
        self._name = name
        self._load_report = load

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="result"):
            yield Static(Text(f"running {self._name} ..."), id="report")
        yield Static(art.result_footer(), id="keys")

    def on_mount(self) -> None:
        self.query_one("#result", VerticalScroll).focus()
        self._load()

    @work
    async def _load(self) -> None:
        report = await self._load_report()
        self.query_one("#report", Static).update(render(report))
