"""The Textual application: the home screen, then the wordmark, output and input box.

Import this module only after checking that Textual is installed.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Center, Vertical
from textual.events import Resize
from textual.filter import Monochrome
from textual.widgets import Input, Static
from textual.worker import Worker

from covenant.cli.output import printable
from covenant.cli.tui import art
from covenant.cli.tui.commands import (
    DOCTOR_CONNECT,
    INIT,
    Command,
    Rejected,
    complete,
    parse,
    suggest,
)
from covenant.cli.tui.connect_run import connect_warning, resolve_trace_path, run_connect
from covenant.cli.tui.results import has_report, preview_init, render
from covenant.cli.tui.status import HomeStatus, load_home_status
from covenant.cli.tui.transcript import Load, Transcript, local_report

# Home screen: below FULL_HEIGHT the shield is half height; below SMALL_HEIGHT it is hidden.
FULL_HEIGHT = 29
SMALL_HEIGHT = 23

# The unprefixed rules are the layout with output; `.home` is the opening screen.
_CSS = f"""
Screen {{ background: {art.BACKGROUND}; color: {art.FOREGROUND}; }}
#body {{ height: 1fr; }}
#body Center {{ height: auto; }}
#header Center {{ align-horizontal: left; }}
#header {{ height: auto; padding: 0 1; margin-bottom: 1; }}
#header Static {{ width: auto; }}
#logo, #small-logo {{ color: {art.ACCENT}; }}
#logo, #small-logo {{ display: none; }}
#transcript {{ height: 1fr; padding: 0 1; }}
.entry {{ margin-bottom: 1; }}
#menu-row {{ display: none; }}
#commands {{ width: auto; }}
#prompt {{ height: 3; background: {art.BACKGROUND}; border: round {art.ACCENT}; }}
#suggestions {{ display: none; height: auto; padding: 0 1; }}
#hint {{ color: {art.MUTED}; width: 100%; }}
#hint, #status, #keys {{ height: 1; padding: 0 1; }}

.home #body {{ align: center middle; }}
.home #header {{ padding: 0; margin: 0; }}
.home #header Center {{ align-horizontal: center; }}
.home #logo {{ display: block; margin-bottom: 1; }}
.home #small-logo {{ margin-bottom: 1; }}
.home #title {{ margin: 0 0 1 0; }}
.home #transcript {{ display: none; }}
.home #menu-row {{ display: block; }}
.home #prompt {{ width: 64; max-width: 90%; margin-bottom: 1; }}
.home #hint {{ width: auto; margin-top: 1; padding: 0; }}
.home #keys {{ margin-top: 1; }}
.home.compact #logo {{ display: none; }}
.home.compact #small-logo {{ display: block; }}
.home.compact #keys {{ margin-top: 0; }}
.home.tiny #small-logo {{ display: none; }}
"""


@dataclass(frozen=True)
class _Job:
    """The command in progress and the transcript block waiting for its report."""

    name: str
    worker: Worker[None]
    block: Static


class CommandInput(Input):
    """The input box. Tab completes a command instead of moving the focus."""

    BINDINGS = [Binding("tab", "complete", "complete", show=False)]

    def action_complete(self) -> None:
        self.fill(complete(self.value))

    def fill(self, text: str) -> None:
        """Replace what is typed with `text`, leaving the cursor at the end."""
        if text != self.value:
            self.value = text
            self.cursor_position = len(text)


class VowApp(App[None]):
    """The shell. The doctor, lint and init commands run; the rest are only recognised.

    It opens on the centred home screen. The first command that has output moves
    the wordmark to the top left and the input box to the bottom, for good. There
    the shield is gone, and typing `/` lists the matching commands under the input.

    One command runs at a time. While a question is open the input box is
    disabled and only `y` agrees, so a second Enter never does.
    """

    TITLE = "covenant"
    CSS = _CSS
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("ctrl+c", "quit", "quit", priority=True),
        Binding("y", "answer(True)", "yes"),
        Binding("n", "answer(False)", "no"),
        Binding("escape", "cancel", "cancel"),
        Binding("up", "select(-1)", "previous command"),
        Binding("down", "select(1)", "next command"),
        Binding("tab", "accept", "complete", priority=True),
        Binding("pageup", "scroll_output(-1)", "scroll up", priority=True),
        Binding("pagedown", "scroll_output(1)", "scroll down", priority=True),
    ]

    def __init__(
        self, status: HomeStatus, *, root: Path = Path("."), no_color: bool = False
    ) -> None:
        super().__init__()
        self._status = status
        self._root = root
        self._job: _Job | None = None
        # The commands listed under the input, and which of them is selected.
        self._suggestions: tuple[Command, ...] = ()
        self._selected = 0
        # Set while a question is open: the name and loader of the command to run on `y`.
        self._question: tuple[str, Load] | None = None
        # Textual already honours `NO_COLOR`; this covers `--no-color`.
        if no_color and not self.no_color:
            self.no_color = True
            self._filters.append(Monochrome())

    def compose(self) -> ComposeResult:
        with Vertical(id="body"):
            with Vertical(id="header"):
                yield Center(Static(art.LOGO, id="logo"))
                yield Center(Static(art.SMALL_LOGO, id="small-logo"))
                yield Center(Static(art.title(), id="title"))
            yield Transcript(id="transcript")
            yield Center(CommandInput(placeholder=art.PROMPT, id="prompt"))
            yield Static(id="suggestions")
            yield Center(Static(art.command_list(), id="commands"), id="menu-row")
            yield Center(Static(art.HINT, id="hint"))
        yield Static(self._status_bar(), id="status")
        yield Static(art.key_footer(), id="keys")

    def on_mount(self) -> None:
        self.screen.add_class("home")
        self.query_one(CommandInput).focus()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Turn off the keys that have nothing to act on."""
        if action == "answer":
            return self._question is not None
        if action == "cancel":
            busy = self._question is not None or self._job is not None
            return busy or bool(self._suggestions)
        if action in ("select", "accept"):
            return bool(self._suggestions)
        return True

    def on_input_changed(self, event: Input.Changed) -> None:
        self._say(art.HINT)
        # The home screen already lists every command.
        home = self.screen.has_class("home")
        self._suggest(() if home else suggest(event.value))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        # With the list open, Enter runs the selected command.
        typed = self._suggestions[self._selected].name if self._suggestions else event.value
        parsed = parse(typed)
        if isinstance(parsed, Rejected):
            self._say(parsed.message)
        elif self._job is not None:
            self._suggest(())  # so that the next Esc cancels, as the message says
            self._say(f"{self._job.name} is still running. Esc cancels it.")
        elif parsed.name == DOCTOR_CONNECT.name:
            self._ask_to_connect(parsed, typed)
        elif parsed.name == INIT.name:
            self._ask_to_init(parsed, typed)
        elif has_report(parsed):
            self._echo(typed)
            self._start(parsed.name, local_report(parsed, self._root))
        else:
            self._say(f"{parsed.name} is not built yet.")

    def action_answer(self, confirmed: bool) -> None:
        if self._question is None:
            return
        name, load = self._question
        self._question = None
        box = self.query_one(CommandInput)
        box.disabled = False
        box.focus()
        self._show_keys(art.key_footer(scrollable=True))
        if confirmed:
            self._start(name, load)
        else:
            self._transcript.add(Text("Not run.", style=art.MUTED))

    def action_select(self, step: int) -> None:
        """Move the selection in the command list, wrapping at either end."""
        self._selected = (self._selected + step) % len(self._suggestions)
        self._show_suggestions()

    def action_accept(self) -> None:
        """Put the selected command in the input box."""
        self.query_one(CommandInput).fill(self._suggestions[self._selected].name)

    def action_cancel(self) -> None:
        """Close the command list, answer no to a question, or drop the running command.

        A thread still runs to the end; an agent process is stopped. `/init` cannot
        be cancelled: its files would be written anyway.
        """
        if self._suggestions:
            self._suggest(())
        elif self._question is not None:
            self.action_answer(False)
        elif self._job is not None and self._job.name != INIT.name:
            job, self._job = self._job, None
            job.worker.cancel()
            job.block.update(Text(f"{job.name} cancelled.", style=art.MUTED))
            self._show_keys(art.key_footer(scrollable=True))

    def action_scroll_output(self, direction: int) -> None:
        if direction < 0:
            self._transcript.scroll_page_up(animate=False)
        else:
            self._transcript.scroll_page_down(animate=False)

    def on_resize(self, event: Resize) -> None:
        self.screen.set_class(event.size.height < FULL_HEIGHT, "compact")
        self.screen.set_class(event.size.height < SMALL_HEIGHT, "tiny")
        self._transcript.show_end()

    @property
    def _transcript(self) -> Transcript:
        return self.query_one(Transcript)

    def _suggest(self, commands: tuple[Command, ...]) -> None:
        if commands != self._suggestions:
            self._suggestions, self._selected = commands, 0
            self._show_suggestions()

    def _show_suggestions(self) -> None:
        listing = self.query_one("#suggestions", Static)
        listing.display = bool(self._suggestions)
        listing.update(art.suggestion_list(self._suggestions, self._selected))
        # The list takes rows from the output; keep its end in view.
        self.call_after_refresh(self._transcript.show_end)

    def _ask_to_connect(self, command: Command, typed: str) -> None:
        """Check the trace path, then run the agent only if the user agrees."""
        try:
            trace = resolve_trace_path(self._root, command.argument) if command.argument else None
        except ValueError as exc:
            self._say(str(exc))
            return
        self._echo(typed)
        self._transcript.add(Text(printable(connect_warning(trace))))
        load = partial(run_connect, self._root, trace, no_color=self.no_color)
        self._ask(command.name, load)

    def _ask_to_init(self, command: Command, typed: str) -> None:
        """Show what `/init` would create, and write only if the user agrees."""
        self._echo(typed)
        preview = preview_init(self._root)
        self._transcript.add(render(preview.report))
        if preview.ask:
            self._ask(command.name, local_report(command, self._root))
        else:
            self._show_keys(art.key_footer(scrollable=True))

    def _ask(self, name: str, load: Load) -> None:
        """Wait for `y` or `n` before starting `load`."""
        self._question = (name, load)
        box = self.query_one(CommandInput)
        box.disabled = True
        self._show_keys(art.confirm_footer())

    def _start(self, name: str, load: Load) -> None:
        block = self._transcript.add(Text(f"running {name} ..."))
        self._job = _Job(name, self.run_worker(self._show_report(name, load, block)), block)
        cancellable = name != INIT.name
        self._show_keys(art.running_footer() if cancellable else art.key_footer(scrollable=True))

    async def _show_report(self, name: str, load: Load, block: Static) -> None:
        report = await load()
        block.update(render(report))
        self._job = None
        if name == INIT.name:
            self._status = load_home_status(self._root)
            self.query_one("#status", Static).update(self._status_bar())
        self._show_keys(art.key_footer(scrollable=True))

    def _echo(self, typed: str) -> None:
        """Move the submitted command from the input box into the transcript, literally."""
        self.screen.remove_class("home")
        self._transcript.add(art.echo(printable(typed.strip())))
        self.query_one(CommandInput).value = ""
        self._suggest(())

    def _status_bar(self) -> Text:
        status = self._status
        return art.status_bar(
            status.project, status.level_label, level_known=status.level is not None
        )

    def _show_keys(self, keys: Text) -> None:
        self.query_one("#keys", Static).update(keys)

    def _say(self, message: str) -> None:
        """Show `message` where the hint is, literally: it can contain typed text."""
        self.query_one("#hint", Static).update(Text(message))
