"""Unit tests for vowlatch.cli.theme."""

from __future__ import annotations

import pytest

from vowlatch.cli.theme import ACCENT, banner, logo_header, verdict_badge, wordmark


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
