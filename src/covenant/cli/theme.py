"""Visual identity: palette, wordmark and verdict badges.

Presentation only. Nothing here is written to stdout in json or yaml mode.
"""

from __future__ import annotations

from rich import box
from rich.console import RenderableType
from rich.panel import Panel
from rich.text import Text

_BOX_PADDING = (0, 2)  # no vertical padding, two columns either side

ACCENT = "bright_magenta"
MUTED = "grey50"
KEPT = "green"
BROKEN = "red"
UNDECIDED = "yellow"
TAGLINE = "Test the vows your agents make."

# Six-row block letters spelling "COVENANT"; the box-drawing characters form the drop shadow.
_LETTERS: tuple[tuple[str, ...], ...] = (
    (" ██████╗", "██╔════╝", "██║     ", "██║     ", "╚██████╗", " ╚═════╝"),
    (" ██████╗ ", "██╔═══██╗", "██║   ██║", "██║   ██║", "╚██████╔╝", " ╚═════╝ "),
    ("██╗   ██╗", "██║   ██║", "██║   ██║", "╚██╗ ██╔╝", " ╚████╔╝ ", "  ╚═══╝  "),
    ("███████╗", "██╔════╝", "█████╗  ", "██╔══╝  ", "███████╗", "╚══════╝"),
    ("███╗   ██╗", "████╗  ██║", "██╔██╗ ██║", "██║╚██╗██║", "██║ ╚████║", "╚═╝  ╚═══╝"),
    (" █████╗ ", "██╔══██╗", "███████║", "██╔══██║", "██║  ██║", "╚═╝  ╚═╝"),
    ("███╗   ██╗", "████╗  ██║", "██╔██╗ ██║", "██║╚██╗██║", "██║ ╚████║", "╚═╝  ╚═══╝"),
    ("████████╗", "╚══██╔══╝", "   ██║   ", "   ██║   ", "   ██║   ", "   ╚═╝   "),
)
# One colour per letter: a candy rainbow from hot pink through orange, yellow and mint to sky blue.
_LETTER_COLOURS = (
    "#ff3d81",
    "#ff6b35",
    "#ffb627",
    "#f4e04d",
    "#7bed9f",
    "#2ee6c5",
    "#38b6ff",
    "#a66bff",
)
# Colours of the shimmer at the leading edge of the startup reveal, newest character first.
_SHIMMER = ("bold bright_white", "bold bright_cyan", "cyan", "bright_blue")
_REVEAL_STAGGER = 2  # columns each row lags behind the one above, giving a diagonal sweep

_STATUS_GLYPHS = {"pass": "✔", "warn": "!", "fail": "✘"}
SPINNER_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

_VERDICTS: dict[str, tuple[str, str, str]] = {
    # verdict: (glyph, plain badge, style)
    "kept": ("✔", "[KEPT]", KEPT),
    "broken": ("✘", "[BROKEN]", BROKEN),
    "undecided": ("?", "[UNDECIDED]", UNDECIDED),
}


def wordmark() -> Text:
    """The six-row "COVENANT" block-letter logo, one gradient colour per letter.

    Solid blocks are bold; the box-drawing shadow is dimmed to give the letters depth.
    """
    text = Text()
    for row in range(len(_LETTERS[0])):
        for letter, colour in zip(_LETTERS, _LETTER_COLOURS, strict=True):
            for char in letter[row]:
                if char == "█":
                    text.append(char, style=f"bold {colour}")
                else:
                    text.append(char, style=f"dim {colour}" if char != " " else None)
        if row < len(_LETTERS[0]) - 1:
            text.append("\n")
    return text


def logo_header(subtitle: str) -> Text:
    """The wordmark with `subtitle` on its own muted row underneath."""
    text = wordmark()
    text.append("\n")
    text.append(subtitle, style=MUTED)
    return text


def banner(version: str) -> Text:
    """Startup banner: logo header with the tagline and version."""
    return logo_header(f"{TAGLINE}  v{version}")


def banner_frame(version: str, progress: float) -> Text:
    """One frame of the startup reveal; `progress` 0 is blank and 1 is exactly `banner(version)`.

    Each row is revealed left to right and lags the one above it. The last few revealed
    characters are tinted with a shimmer before settling into their final styles.
    `progress` is clamped to the 0..1 range.
    """
    lines = banner(version).split("\n")
    width = max(line.cell_len for line in lines)
    total = width + _REVEAL_STAGGER * (len(lines) - 1) + len(_SHIMMER)
    lead = int(max(0.0, min(1.0, progress)) * total)
    frame = Text()
    for row, line in enumerate(lines):
        reached = lead - row * _REVEAL_STAGGER  # characters this row has revealed so far
        shimmer_end = max(0, min(reached, len(line)))
        settled_end = max(0, min(reached - len(_SHIMMER), len(line)))
        frame.append_text(line[:settled_end])
        for pos in range(settled_end, shimmer_end):
            frame.append(line.plain[pos], style=_SHIMMER[reached - 1 - pos])
        if row < len(lines) - 1:
            frame.append("\n")
    return frame


def boxed(content: RenderableType, *, width: int | None = None) -> Panel:
    """Wrap `content` in a rounded, accent-coloured border.

    Pass `width` to pin the box size (animation frames need a stable frame);
    otherwise it shrinks to fit. Rich caps it at the terminal width either way.
    """
    return Panel(
        content,
        box=box.ROUNDED,
        border_style=ACCENT,
        padding=_BOX_PADDING,
        expand=width is not None,  # Rich only honours a pinned width when expanding
        width=width,
    )


def boxed_width(content: Text) -> int:
    """Width of the box `boxed` draws around `content`: widest line plus padding and border."""
    inner = max(line.cell_len for line in content.split("\n"))
    return inner + 2 * _BOX_PADDING[1] + 2


def status_glyph(status: str) -> str:
    """Tick, bang or cross for a doctor status word; empty for an unknown status."""
    return _STATUS_GLYPHS.get(status, "")


def spinner_frame(tick: int) -> str:
    """Spinner character for animation step `tick`; cycles forever."""
    return SPINNER_FRAMES[tick % len(SPINNER_FRAMES)]


def verdict_badge(verdict: str, *, plain: bool = False) -> Text:
    """Glyph and label for a verdict; `plain` gives an ASCII-safe `[KEPT]` style badge.

    Raises:
        ValueError: if `verdict` is not kept, broken or undecided.
    """
    try:
        glyph, badge, style = _VERDICTS[verdict]
    except KeyError:
        raise ValueError(f"unknown verdict: {verdict!r}") from None
    if plain:
        return Text(badge)
    return Text(f"{glyph} {verdict}", style=f"bold {style}")
