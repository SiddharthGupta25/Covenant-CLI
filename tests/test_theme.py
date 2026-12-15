"""Unit tests for vowlatch.cli.theme."""

from __future__ import annotations

import pytest

from vowlatch.cli.theme import (
    ACCENT,
    SPINNER_FRAMES,
    banner,
    banner_frame,
    logo_header,
    spinner_frame,
    status_glyph,
    verdict_badge,
    wordmark,
)


def test_wordmark_has_two_rows() -> None:
    assert len(wordmark().plain.splitlines()) == 2


def test_wordmark_rows_have_equal_width() -> None:
    rows = wordmark().plain.splitlines()

    assert len(rows[0]) == len(rows[1])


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


def test_wordmark_vow_part_uses_accent_color() -> None:
    assert any(ACCENT in str(span.style) for span in wordmark().spans)


def test_banner_contains_wordmark_tagline_and_version() -> None:
    plain = banner("1.2.3").plain

    assert "Test AI agents against the promises in a charter." in plain
    assert plain.endswith("v1.2.3")


def test_logo_header_has_four_rows_with_icon_first() -> None:
    rows = logo_header("sub").plain.splitlines()

    assert len(rows) == 4
    assert rows[0].startswith(" ▄▀▀▀▀▄ ")


def test_logo_header_places_wordmark_beside_icon_and_subtitle_below() -> None:
    rows = logo_header("sub").plain.splitlines()
    word = wordmark().plain.splitlines()

    assert word[0] in rows[1]
    assert word[1] in rows[2]
    assert rows[3].endswith("sub")


def _icon(subtitle: str = "sub") -> list[str]:
    return [row[:8] for row in logo_header(subtitle).plain.splitlines()]


def test_logo_header_icon_is_mirrored_left_to_right() -> None:
    assert all(row == row[::-1] for row in _icon())


def test_logo_header_icon_is_mirrored_top_to_bottom() -> None:
    swap = str.maketrans("▄▀", "▀▄")
    icon = _icon()

    assert [row.translate(swap) for row in icon] == icon[::-1]


def test_logo_header_icon_rows_are_eight_cells_wide() -> None:
    assert all(len(row) == 8 for row in _icon())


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
