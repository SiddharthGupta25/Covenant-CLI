"""Unit tests for covenance.cli.theme."""

from __future__ import annotations

import pytest

from covenance.cli.theme import (
    ACCENT,
    BRAND,
    MARK,
    MOTTO,
    SMALL_MARK,
    SPINNER_FRAMES,
    WORDMARK,
    banner,
    banner_frame,
    logo_header,
    spinner_frame,
    status_glyph,
    verdict_badge,
)


@pytest.mark.parametrize(("mark", "rows"), [(MARK, 10), (SMALL_MARK, 7)])
def test_mark_rows_have_equal_width(mark: str, rows: int) -> None:
    lines = mark.split("\n")

    assert len(lines) == rows
    assert len({len(line) for line in lines}) == 1


def test_logo_header_fits_in_an_80_column_terminal() -> None:
    assert max(map(len, logo_header("v10.20.30").plain.split("\n"))) <= 80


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


def test_accent_is_the_brand_amber() -> None:
    assert ACCENT == BRAND == "#f2b84b"


def test_logo_header_draws_the_mark_in_the_brand_colour() -> None:
    text = logo_header("sub")

    painted = [text.plain[s.start : s.end] for s in text.spans if s.style == BRAND]
    assert painted == MARK.split("\n")


def test_banner_contains_mark_wordmark_motto_and_version() -> None:
    plain = banner("1.2.3").plain

    assert MARK.split("\n")[0] in plain
    assert WORDMARK in plain
    assert MOTTO in plain
    assert "v1.2.3" in plain


def test_logo_header_puts_text_to_the_right_of_the_mark() -> None:
    rows = logo_header("sub").plain.split("\n")

    for row, art in zip(rows, MARK.split("\n"), strict=True):
        assert row.startswith(art)
    assert rows[3].endswith(WORDMARK)
    assert rows[4].endswith(MOTTO)
    assert rows[6].endswith("sub")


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
