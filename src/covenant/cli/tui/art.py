"""Text of the home screen and its colours. Presentation only, no Textual."""

from __future__ import annotations

from rich.text import Text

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
WORDMARK = "C O V E N A N T"
MOTTO = "promises, kept."
HINT = "undecided is never a pass."
PROMPT = "❯"

COMMANDS: tuple[tuple[str, str], ...] = (
    ("/doctor", "check this machine"),
    ("/lint", "validate charters"),
    ("/init", "new project"),
    ("/trial run", "judge the agent"),
    ("/theme", "change colours"),
)


def title() -> Text:
    """The spaced wordmark over the motto."""
    return Text.assemble((WORDMARK, f"bold {FOREGROUND}"), "\n", (MOTTO, SUBTLE))


def command_list() -> Text:
    """The commands in two aligned columns."""
    width = max(len(name) for name, _ in COMMANDS) + 4
    text = Text()
    for index, (name, description) in enumerate(COMMANDS):
        newline = "\n" if index else ""
        text.append(f"{newline}{name:<{width}}", style=f"bold {ACCENT}")
        text.append(description, style=MUTED)
    return text


def status_bar(project: str | None, level_label: str, *, level_known: bool) -> Text:
    """`◆ covenant  <project>  <level>  offline`; the project name is shown literally."""
    text = Text.assemble((" ◆ covenant ", f"bold {BACKGROUND} on {ACCENT}"), "  ")
    text.append(project if project is not None else "no project", style=SUBTLE)
    text.append("  ")
    text.append(level_label, style=TEAL if level_known else MUTED)
    text.append("  offline", style=MUTED)
    return text


def key_footer() -> Text:
    """Only keys that do something are listed."""
    return Text.assemble(("ctrl+c", f"bold {ACCENT}"), (" quit", MUTED))
