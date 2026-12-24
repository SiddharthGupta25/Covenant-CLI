"""Visual identity: palette, logo and verdict badges.

Presentation only. Nothing here is written to stdout in json or yaml mode.
"""

from __future__ import annotations

from rich.text import Text

# The brand amber of the logo files in `docs/assets/`.
BRAND = "#f2b84b"
ACCENT = BRAND
MUTED = "grey50"
KEPT = "green"
BROKEN = "red"
UNDECIDED = "yellow"
TAGLINE = "Test the vows your agents make."

WORDMARK = "C O V E N A N T"
MOTTO = "promises, kept."

# The logo mark, a hexagon with a "C" and a check mark cut out, drawn with half blocks.
MARK = "\n".join(
    (
        "      ▄███▄      ",
        "  ▄▄█████████▄▄  ",
        "▄████▀     ▀████▄",
        "███▀ ▄█████▄▄████",
        "███ ▄█▀██▀ ██████",
        "███ ▀█   ▄███████",
        "███▄ ▀█████▀▀████",
        "▀████▄     ▄████▀",
        "  ▀▀█████████▀▀  ",
        "      ▀███▀      ",
    )
)
# The same mark in 7 rows, for short terminals.
SMALL_MARK = "\n".join(
    (
        "   ▄▄███▄▄   ",
        "▄███▀▀▀▀▀███▄",
        "███ ▄███▄▄███",
        "██ █▀▀▀ ▄████",
        "███ ▀███▀▀███",
        "▀███▄▄▄▄▄███▀",
        "   ▀▀███▀▀   ",
    )
)
_LOCKUP_GAP = " " * 4
# Colours of the shimmer at the leading edge of the startup reveal, newest character first.
_SHIMMER = ("bold bright_white", "bold #ffe3a8", "#ffd27a", "#b98a32")
_REVEAL_STAGGER = 2  # columns each row lags behind the one above, giving a diagonal sweep

_STATUS_GLYPHS = {"pass": "✔", "warn": "!", "fail": "✘"}
SPINNER_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

_VERDICTS: dict[str, tuple[str, str, str]] = {
    # verdict: (glyph, plain badge, style)
    "kept": ("✔", "[KEPT]", KEPT),
    "broken": ("✘", "[BROKEN]", BROKEN),
    "undecided": ("?", "[UNDECIDED]", UNDECIDED),
}


def logo_header(subtitle: str) -> Text:
    """The mark with the wordmark, motto and muted `subtitle` to its right."""
    beside = {3: (WORDMARK, "bold"), 4: (MOTTO, MUTED), 6: (subtitle, MUTED)}
    text = Text()
    for row, art in enumerate(MARK.split("\n")):
        if row:
            text.append("\n")
        text.append(art, style=BRAND)
        if row in beside:
            label, style = beside[row]
            text.append(_LOCKUP_GAP)
            text.append(label, style=style)
    return text


def banner(version: str) -> Text:
    """Startup banner: the logo lockup with the version."""
    return logo_header(f"v{version}")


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
