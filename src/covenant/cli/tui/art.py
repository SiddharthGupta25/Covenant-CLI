"""Text of the home screen and its colours. Presentation only, no Textual."""

from __future__ import annotations

from rich.text import Text

from covenant.cli.tui.commands import COMMANDS, Command

BACKGROUND = "#0f1117"
ACCENT = "#f2b84b"
FOREGROUND = "#e8e8f0"
SUBTLE = "#9aa4b2"
MUTED = "#6e7681"
TEAL = "#56d4c8"

# The shield, 20 columns by 11 rows.
LOGO = "\n".join(
    (
        "        ████        ",
        "    ████    ████    ",
        "████            ████",
        "██      ██████    ██",
        "██    ██          ██",
        "██    ██          ██",
        "██    ██          ██",
        "██      ██████    ██",
        "████            ████",
        "    ████    ████    ",
        "        ████        ",
    )
)


def _half_height(art: str) -> str:
    """Draw two rows of block art in each terminal row, using half blocks."""
    rows = art.split("\n")
    rows += [" " * len(rows[0])] * (len(rows) % 2)
    glyphs = {(True, True): "█", (True, False): "▀", (False, True): "▄", (False, False): " "}
    return "\n".join(
        "".join(glyphs[top != " ", bottom != " "] for top, bottom in zip(upper, lower, strict=True))
        for upper, lower in zip(rows[::2], rows[1::2], strict=True)
    )


# The same shield in 6 rows, for short terminals.
SMALL_LOGO = _half_height(LOGO)
WORDMARK = "C O V E N A N T"
MOTTO = "promises, kept."
HINT = "undecided is never a pass."
PROMPT = "❯"


def title() -> Text:
    """The spaced wordmark over the motto."""
    return Text.assemble((WORDMARK, f"bold {FOREGROUND}"), "\n", (MOTTO, SUBTLE))


def _name_width() -> int:
    return max(len(command.name) for command in COMMANDS) + 4


def suggestion_list(commands: tuple[Command, ...], selected: int) -> Text:
    """The commands matching the input. A marker, not only colour, shows the selected one."""
    width = _name_width()
    text = Text()
    for index, command in enumerate(commands):
        chosen = index == selected
        newline = "\n" if index else ""
        text.append(f"{newline}{PROMPT if chosen else ' '} ", style=f"bold {ACCENT}")
        text.append(f"{command.name:<{width}}", style=f"bold {ACCENT}" if chosen else SUBTLE)
        text.append(command.description, style=FOREGROUND if chosen else MUTED)
    return text


def command_list() -> Text:
    """The commands in two aligned columns."""
    width = _name_width()
    text = Text()
    for index, command in enumerate(COMMANDS):
        newline = "\n" if index else ""
        text.append(f"{newline}{command.name:<{width}}", style=f"bold {ACCENT}")
        text.append(command.description, style=MUTED)
    return text


def status_bar(project: str | None, level_label: str, *, level_known: bool) -> Text:
    """`◆ covenant  <project>  <level>  offline`; the project name is shown literally."""
    text = Text.assemble((" ◆ covenant ", f"bold {BACKGROUND} on {ACCENT}"), "  ")
    text.append(project if project is not None else "no project", style=SUBTLE)
    text.append("  ")
    text.append(level_label, style=TEAL if level_known else MUTED)
    text.append("  offline", style=MUTED)
    return text


def echo(typed: str) -> Text:
    """A submitted command, as it appears above its output."""
    return Text.assemble((f"{PROMPT} ", f"bold {ACCENT}"), (typed, "bold"))


def running_footer() -> Text:
    """The keys that work while a command runs."""
    key = f"bold {ACCENT}"
    return Text.assemble(("esc", key), (" cancel  ", MUTED), ("ctrl+c", key), (" quit", MUTED))


def confirm_footer() -> Text:
    """The keys that answer a confirmation."""
    key = f"bold {ACCENT}"
    return Text.assemble(("y", key), (" run  ", MUTED), ("n/esc", key), (" cancel", MUTED))


def key_footer(*, scrollable: bool = False) -> Text:
    """Only keys that do something are listed."""
    key = f"bold {ACCENT}"
    scroll = (("pgup/pgdn", key), (" scroll  ", MUTED)) if scrollable else ()
    return Text.assemble(
        ("tab", key),
        (" complete  ", MUTED),
        ("enter", key),
        (" run  ", MUTED),
        *scroll,
        ("ctrl+c", key),
        (" quit", MUTED),
    )
