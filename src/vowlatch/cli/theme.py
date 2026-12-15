"""Visual identity: palette, wordmark and verdict badges.

Presentation only. Nothing here is written to stdout in json or yaml mode.
"""

from __future__ import annotations

from rich.text import Text

ACCENT = "bright_magenta"
MUTED = "grey50"
KEPT = "green"
BROKEN = "red"
UNDECIDED = "yellow"
TAGLINE = "Test AI agents against the promises in a charter."

# Two rows of half-block letters: "vow" bright, "latch" muted.
_VOW = ("█ █ █▀█ █   █", "▀▄▀ █▄█ ▀▄▀▄▀")
_LATCH = ("█   ▄▀█ ▀█▀ █▀▀ █ █", "█▄▄ █▀█  █  █▄▄ █▀█")

# Four-row concentric-ring icon shown beside the wordmark.
_ICON = (" ▄▀▀▀▀▄ ", "█ █▀▀█ █", "█ █▄▄█ █", " ▀▄▄▄▄▀ ")
_WORDMARK_ROW = 1  # wordmark occupies icon rows 1-2; subtitle sits on the last row

_VERDICTS: dict[str, tuple[str, str, str]] = {
    # verdict: (glyph, plain badge, style)
    "kept": ("✔", "[KEPT]", KEPT),
    "broken": ("✘", "[BROKEN]", BROKEN),
    "undecided": ("?", "[UNDECIDED]", UNDECIDED),
}


def wordmark() -> Text:
    """The two-row block-letter logo."""
    text = Text()
    for row, (vow, latch) in enumerate(zip(_VOW, _LATCH, strict=True)):
        text.append(vow, style=f"bold {ACCENT}")
        text.append("  ")
        text.append(latch, style=MUTED)
        if row == 0:
            text.append("\n")
    return text


def logo_header(subtitle: str) -> Text:
    """Ring icon beside the wordmark, with `subtitle` on the bottom row."""
    last = len(_ICON) - 1
    text = Text()
    for row, icon in enumerate(_ICON):
        text.append(icon, style=f"bold {ACCENT}")
        text.append("   ")
        word_row = row - _WORDMARK_ROW
        if 0 <= word_row < len(_VOW):
            text.append(_VOW[word_row], style=f"bold {ACCENT}")
            text.append("  ")
            text.append(_LATCH[word_row], style=MUTED)
        elif row == last:
            text.append(subtitle, style=MUTED)
        if row < last:
            text.append("\n")
    return text


def banner(version: str) -> Text:
    """Startup banner: logo header with the tagline and version."""
    return logo_header(f"{TAGLINE}  v{version}")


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
