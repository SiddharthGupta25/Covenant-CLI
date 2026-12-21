"""The Textual application: the home screen.

Import this module only after checking that Textual is installed.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Center, Vertical
from textual.events import Resize
from textual.filter import Monochrome
from textual.widgets import Input, Static

from covenant.cli.tui import art
from covenant.cli.tui.commands import DOCTOR_CONNECT, Command, Rejected, complete, parse
from covenant.cli.tui.connect_run import connect_warning, resolve_trace_path, run_connect
from covenant.cli.tui.results import has_report
from covenant.cli.tui.screens import ConfirmScreen, ResultScreen, local_report
from covenant.cli.tui.status import HomeStatus

# Below FULL_HEIGHT the shield is drawn at half height; below SMALL_HEIGHT it is hidden.
FULL_HEIGHT = 30
SMALL_HEIGHT = 24

_CSS = f"""
Screen {{ background: {art.BACKGROUND}; color: {art.FOREGROUND}; }}
#home {{ height: 1fr; align: center middle; }}
#home Center {{ height: auto; }}
#home Static {{ width: auto; }}
#logo, #small-logo {{ color: {art.ACCENT}; margin-bottom: 1; }}
#small-logo {{ display: none; }}
#title {{ margin-bottom: 1; }}
#prompt {{
    width: 64; max-width: 90%; height: 3; margin-bottom: 1;
    background: {art.BACKGROUND}; border: round {art.ACCENT};
}}
#hint {{ color: {art.MUTED}; margin-top: 1; height: 1; }}
#status, #keys {{ height: 1; padding: 0 1; }}
#keys {{ margin-top: 1; }}
#result {{ height: 1fr; padding: 0 1; }}
.compact #logo {{ display: none; }}
.compact #small-logo {{ display: block; }}
.tiny #small-logo {{ display: none; }}
.compact #keys {{ margin-top: 0; }}
"""


class CommandInput(Input):
    """The input box. Tab completes a command instead of moving the focus."""

    BINDINGS = [Binding("tab", "complete", "complete", show=False)]

    def action_complete(self) -> None:
        completed = complete(self.value)
        if completed != self.value:
            self.value = completed
            self.cursor_position = len(completed)


class VowApp(App[None]):
    """The home screen. The doctor and lint commands run; the rest are only recognised."""

    TITLE = "covenant"
    CSS = _CSS
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [Binding("ctrl+c", "quit", "quit", priority=True)]

    def __init__(
        self, status: HomeStatus, *, root: Path = Path("."), no_color: bool = False
    ) -> None:
        super().__init__()
        self._status = status
        self._root = root
        # Textual already honours `NO_COLOR`; this covers `--no-color`.
        if no_color and not self.no_color:
            self.no_color = True
            self._filters.append(Monochrome())

    def compose(self) -> ComposeResult:
        with Vertical(id="home"):
            yield Center(Static(art.LOGO, id="logo"))
            yield Center(Static(art.SMALL_LOGO, id="small-logo"))
            yield Center(Static(art.title(), id="title"))
            yield Center(CommandInput(placeholder=art.PROMPT, id="prompt"))
            yield Center(Static(art.command_list(), id="commands"))
            yield Center(Static(art.HINT, id="hint"))
        status = self._status
        yield Static(
            art.status_bar(
                status.project, status.level_label, level_known=status.level is not None
            ),
            id="status",
        )
        yield Static(art.key_footer(), id="keys")

    def on_mount(self) -> None:
        self.query_one(CommandInput).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        self._say(art.HINT)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        parsed = parse(event.value)
        if isinstance(parsed, Rejected):
            self._say(parsed.message)
        elif parsed.name == DOCTOR_CONNECT.name:
            self._ask_to_connect(parsed)
        elif has_report(parsed):
            screen = ResultScreen(parsed.name, local_report(parsed, self._root))
            self.push_screen(screen, self._clear_input)
        else:
            self._say(f"{parsed.name} is not built yet.")

    def _ask_to_connect(self, command: Command) -> None:
        """Check the trace path, then run the agent only if the user agrees."""
        try:
            trace = resolve_trace_path(self._root, command.argument) if command.argument else None
        except ValueError as exc:
            self._say(str(exc))
            return
        self.push_screen(ConfirmScreen(connect_warning(trace)), partial(self._connect, trace))

    def _connect(self, trace: Path | None, confirmed: bool | None) -> None:
        if not confirmed:
            self._say("Not run.")
            return
        load = partial(run_connect, self._root, trace, no_color=self.no_color)
        self.push_screen(ResultScreen(DOCTOR_CONNECT.name, load), self._clear_input)

    def _clear_input(self, result: None) -> None:
        self.screen_stack[0].query_one(CommandInput).value = ""

    def _say(self, message: str) -> None:
        """Show `message` where the hint is, literally: it can contain typed text."""
        self.screen_stack[0].query_one("#hint", Static).update(Text(message))

    def on_resize(self, event: Resize) -> None:
        # The home screen, which may be under a result screen.
        home = self.screen_stack[0]
        home.set_class(event.size.height < FULL_HEIGHT, "compact")
        home.set_class(event.size.height < SMALL_HEIGHT, "tiny")
