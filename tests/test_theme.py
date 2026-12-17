"""Unit tests for covenant.cli.theme."""

from __future__ import annotations

import pytest
from rich.console import Console

from covenant.cli.theme import (
    ACCENT,
    SPINNER_FRAMES,
    banner,
    banner_frame,
    boxed,
    boxed_width,
    logo_header,
    spinner_frame,
    status_glyph,
    verdict_badge,
    wordmark,
)


def test_wordmark_has_six_rows() -> None:
    assert len(wordmark().plain.splitlines()) == 6


def test_wordmark_rows_have_equal_width() -> None:
    rows = wordmark().plain.splitlines()

    assert len({len(row) for row in rows}) == 1


def test_wordmark_fits_in_an_80_column_terminal() -> None:
    assert len(wordmark().plain.splitlines()[0]) <= 80


@pytest.mark.parametrize(
    ("verdict", "expected"),
    [("kept", "✔ kept"), ("broken", "✘ broken"), ("undecided", "? undecided")],
)
def test_verdict_badge_styled_shows_glyph_and_name(verdict: str, expected: str) -> None:
    assert verdict_badge(verdict).plain == expected


@pytest.mark.parametrize(
    ("verdict", "expected"),
    [("kept", "[KEPT]"), ("broken", "[BROKEN]"), ("undecided", "[UNDECIDED]")],
)
def test_verdict_badge_plain_is_ascii_safe(verdict: str, expected: str) -> None:
    badge = verdict_badge(verdict, plain=True).plain

    assert badge == expected
    assert badge.isascii()


@pytest.mark.parametrize("verdict", ["", "KEPT", "pass", "maybe"])
def test_verdict_badge_unknown_value_raises_value_error(verdict: str) -> None:
    with pytest.raises(ValueError, match="unknown verdict"):
        verdict_badge(verdict)


def test_accent_is_bright_magenta() -> None:
    assert ACCENT == "bright_magenta"


def test_wordmark_letters_use_distinct_gradient_colours() -> None:
    colours = {str(span.style).split()[-1] for span in wordmark().spans}

    assert len(colours) == 8


def test_banner_contains_wordmark_tagline_and_version() -> None:
    plain = banner("1.2.3").plain

    assert "Test the vows your agents make." in plain
    assert plain.endswith("v1.2.3")


def test_logo_header_puts_subtitle_below_wordmark() -> None:
    rows = logo_header("sub").plain.splitlines()

    assert rows[:-1] == wordmark().plain.splitlines()
    assert rows[-1] == "sub"


def test_banner_frame_at_zero_progress_is_blank() -> None:
    assert banner_frame("1.2.3", 0.0).plain.strip() == ""


def test_banner_frame_at_full_progress_equals_static_banner() -> None:
    frame = banner_frame("1.2.3", 1.0)

    assert frame.plain == banner("1.2.3").plain
    assert frame == banner("1.2.3")


def test_banner_frame_midway_is_partial_and_keeps_layout() -> None:
    full = banner("1.2.3").plain
    frame = banner_frame("1.2.3", 0.5).plain

    assert frame.count("\n") == full.count("\n")
    assert (
        0
        < len(frame.replace(" ", "").replace("\n", ""))
        < len(full.replace(" ", "").replace("\n", ""))
    )


@pytest.mark.parametrize("progress", [-1.0, 2.0])
def test_banner_frame_out_of_range_progress_is_clamped(progress: float) -> None:
    expected = banner_frame("1.2.3", 0.0 if progress < 0 else 1.0)

    assert banner_frame("1.2.3", progress) == expected


@pytest.mark.parametrize(
    ("status", "glyph"), [("pass", "✔"), ("warn", "!"), ("fail", "✘"), ("other", "")]
)
def test_status_glyph_maps_known_statuses_and_blank_for_unknown(status: str, glyph: str) -> None:
    assert status_glyph(status) == glyph


def test_spinner_frame_cycles_through_all_frames() -> None:
    assert spinner_frame(0) == spinner_frame(len(SPINNER_FRAMES))
    assert {spinner_frame(i) for i in range(len(SPINNER_FRAMES))} == set(SPINNER_FRAMES)


def _render(renderable: object, width: int = 120) -> list[str]:
    console = Console(width=width, force_terminal=False, color_system=None, safe_box=False)
    with console.capture() as cap:
        console.print(renderable)
    return cap.get().splitlines()


def test_boxed_draws_rounded_border_around_content() -> None:
    lines = _render(boxed(banner("1.2.3")))

    assert lines[0].startswith("╭") and lines[0].endswith("╮")
    assert lines[-1].startswith("╰") and lines[-1].endswith("╯")
    assert all(line.startswith("│") for line in lines[1:-1])


def test_boxed_width_matches_rendered_width() -> None:
    content = banner("1.2.3")

    lines = _render(boxed(content))

    assert {len(line) for line in lines} == {boxed_width(content)}


def test_boxed_frames_with_pinned_width_keep_a_stable_size() -> None:
    width = boxed_width(banner("1.2.3"))

    sizes = {
        (len(lines), len(lines[0]))
        for progress in (0.0, 0.5, 1.0)
        for lines in [_render(boxed(banner_frame("1.2.3", progress), width=width))]
    }

    assert len(sizes) == 1
