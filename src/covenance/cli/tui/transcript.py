"""The scrolling output area between the header and the input box.

Import this module only after checking that Textual is installed.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from rich.text import Text
from textual.containers import VerticalScroll
from textual.widgets import Static

from covenance.cli.tui.commands import Command
from covenance.cli.tui.results import Report, build_report

Load = Callable[[], Awaitable[Report]]


def local_report(command: Command, root: Path) -> Load:
    """A loader that builds `command`'s report in a thread."""

    async def load() -> Report:
        return await asyncio.to_thread(build_report, command, root)

    return load


class _Entry(Static):
    """One block of output. It scrolls into view when it is laid out or replaced."""

    def on_resize(self) -> None:
        if isinstance(self.parent, Transcript):
            self.parent.show_end()


class Transcript(VerticalScroll):
    """Everything said so far, oldest first. New entries scroll into view.

    It never takes the focus, so typing always reaches the input box.
    """

    can_focus = False

    def add(self, content: Text) -> Static:
        """Append `content` and return its block, so it can be replaced later."""
        block = _Entry(content, classes="entry")
        self.mount(block)
        return block

    def show_end(self) -> None:
        """Scroll to the newest output."""
        self.scroll_end(animate=False)
