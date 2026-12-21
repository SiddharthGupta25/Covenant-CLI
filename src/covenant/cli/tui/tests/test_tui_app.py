"""The home screen, driven headlessly through Textual's test pilot."""

from __future__ import annotations

import asyncio

import pytest
from textual.filter import Monochrome
from textual.widgets import Input, Static

from covenant.cli.tui import art
from covenant.cli.tui.app import VowApp
from covenant.cli.tui.status import HomeStatus

_STATUS = HomeStatus(project="support-bot", level=2, note="")


@pytest.fixture(autouse=True)
def _colour_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)


def _screen_text(app: VowApp) -> str:
    """The characters on screen, row by row."""
    strips = app.screen._compositor.render_strips()
    return "\n".join(strip.text for strip in strips)


def _render(app: VowApp, size: tuple[int, int]) -> str:
    async def scenario() -> str:
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            return _screen_text(app)

    return asyncio.run(scenario())


def test_home_screen_shows_every_part_of_the_design() -> None:
    text = _render(VowApp(_STATUS), (120, 45))

    for expected in (
        "████            ████",
        "C O V E N A N T",
        "promises, kept.",
        "/doctor",
        "/doctor --connect",
        "/lint",
        "/init",
        "/trial run",
        "/theme",
        "undecided is never a pass.",
        "support-bot",
        "L2 traced",
        "offline",
        "ctrl+c quit",
    ):
        assert expected in text
    assert "vow connect" not in text


@pytest.mark.parametrize(
    ("height", "logo"),
    [(30, art.LOGO), (29, art.SMALL_LOGO), (24, art.SMALL_LOGO), (23, "")],
)
def test_home_screen_fits_the_shield_to_the_terminal_height(height: int, logo: str) -> None:
    text = _render(VowApp(_STATUS), (80, height))

    for row in logo.split("\n"):
        assert row.strip() in text
    assert ("▀" in text or "█" in text) is bool(logo)
    for expected in ("C O V E N A N T", "/theme", "never a pass", "L2 traced", "ctrl+c quit"):
        assert expected in text


def test_home_screen_shows_a_project_name_literally() -> None:
    status = HomeStatus(project="[red]bot[/]", level=None, note="no runs yet")

    text = _render(VowApp(status), (120, 45))

    assert "[red]bot[/]" in text
    assert "no runs yet" in text


def test_ctrl_c_quits_cleanly_from_the_input_box() -> None:
    async def scenario() -> int | None:
        app = VowApp(_STATUS)
        async with app.run_test() as pilot:
            await pilot.press(*"/lint", "ctrl+c")
            await pilot.pause()
        assert not app.is_running
        return app.return_code

    assert asyncio.run(scenario()) in (None, 0)


def _type(*keys: str, value: str | None = None) -> tuple[str, str, bool]:
    """Press `keys` on the home screen; return the input, the screen text and input focus."""

    async def scenario() -> tuple[str, str, bool]:
        app = VowApp(_STATUS)
        async with app.run_test(size=(80, 24)) as pilot:
            box = app.query_one("#prompt", Input)
            if value is not None:
                box.value = value
            await pilot.press(*keys)
            await pilot.pause()
            return box.value, _screen_text(app), box.has_focus

    return asyncio.run(scenario())


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        (("tab",), ""),
        ((*"/do", "tab"), "/doctor"),
        ((*"/tr", "tab"), "/trial run"),
        ((*"/x", "tab"), "/x"),
    ],
)
def test_tab_completes_and_keeps_the_focus(keys: tuple[str, ...], expected: str) -> None:
    value, _, focused = _type(*keys)

    assert value == expected
    assert focused


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("", "Type a command, for example /doctor."),
        ("/nope", "Unknown command: /nope"),
        ("[red]x[/]", "Unknown command: [red]x[/]"),
        ("/a\x1b[2J", "Unknown command: /a\\x1b[2J"),
        ("/init", "/init is not built yet."),
        ("/trial run", "/trial run is not built yet."),
    ],
)
def test_enter_shows_a_message_and_keeps_the_app_running(value: str, message: str) -> None:
    kept, text, _ = _type("enter", value=value)

    assert message in text
    assert kept == value


def test_typing_again_brings_the_hint_back() -> None:
    _, text, _ = _type("enter", "x")

    assert "undecided is never a pass." in text
    assert "Type a command" not in text


@pytest.mark.parametrize(
    ("no_color_flag", "env", "monochrome"),
    [(False, None, False), (True, None, True), (False, "1", True), (True, "1", True)],
)
def test_colour_is_removed_by_the_flag_or_the_environment(
    monkeypatch: pytest.MonkeyPatch, no_color_flag: bool, env: str | None, monochrome: bool
) -> None:
    if env is not None:
        monkeypatch.setenv("NO_COLOR", env)

    async def scenario() -> tuple[int, set[bool]]:
        app = VowApp(_STATUS, no_color=no_color_flag)
        async with app.run_test(size=(120, 45)) as pilot:
            await pilot.pause()
            app.query_one("#logo", Static)
            filters = [f for f in app._filters if isinstance(f, Monochrome)]
            background = app.screen.styles.background
            grey: set[bool] = set()
            for strip in app.screen._compositor.render_strips():
                for colour_filter in filters:
                    strip = strip.apply_filter(colour_filter, background)
                for segment in strip:
                    style = segment.style
                    if style and style.color and style.color.triplet:
                        red, green, blue = style.color.triplet
                        grey.add(red == green == blue)
            return len(filters), grey

    count, grey = asyncio.run(scenario())

    assert count == int(monochrome)
    assert (False not in grey) is monochrome
