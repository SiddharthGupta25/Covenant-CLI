"""The home screen, driven headlessly through Textual's test pilot."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from textual.filter import Monochrome
from textual.widgets import Input, Static

from covenant.cli.tui import art
from covenant.cli.tui.app import VowApp
from covenant.cli.tui.commands import COMMANDS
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
    [(29, art.LOGO), (28, art.SMALL_LOGO), (23, art.SMALL_LOGO), (22, "")],
)
def test_home_screen_fits_the_shield_to_the_terminal_height(height: int, logo: str) -> None:
    text = _render(VowApp(_STATUS), (80, height))

    for row in logo.split("\n"):
        assert row.strip() in text
    assert ("▀" in text or "█" in text) is bool(logo)
    for expected in ("C O V E N A N T", "/trial run", "never a pass", "L2 traced", "ctrl+c quit"):
        assert expected in text


def _rows_after(*keys: str, size: tuple[int, int]) -> list[str]:
    async def scenario() -> list[str]:
        app = VowApp(_STATUS)
        async with app.run_test(size=size) as pilot:
            await pilot.press(*keys)
            await app.workers.wait_for_complete()
            await pilot.pause(0.2)
            return _screen_text(app).split("\n")

    return asyncio.run(scenario())


def test_the_home_screen_centres_the_shield_and_the_input() -> None:
    rows = _render(VowApp(_STATUS), (120, 45)).split("\n")

    title = next(row for row in rows if "C O V E N A N T" in row)
    box = next(row for row in rows if "╭" in row)
    assert abs((len(title) - len(title.lstrip())) - (120 - len("promises, kept.")) // 2) <= 1
    assert box.index("╭") == (120 - 64) // 2


def test_a_rejected_command_stays_on_the_home_screen() -> None:
    rows = _rows_after(*"/nope", "enter", size=(120, 45))

    assert any("/trial run" in row for row in rows)
    assert rows[0].strip() == ""


def test_a_command_moves_the_wordmark_top_left_and_drops_the_shield(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)

    rows = _rows_after(*"/lint", "enter", size=(120, 45))

    assert rows[0].startswith(" C O V E N A N T")
    assert not any("▀" in row or "████" in row for row in rows)
    assert not any("/trial run" in row for row in rows)
    assert art.PROMPT in rows[-5]
    assert "undecided is never a pass." in rows[-3]
    assert "support-bot" in rows[-2]
    assert "pgup/pgdn scroll" in rows[-1]


def _chat(*keys: str) -> tuple[str, str]:
    """Run `/lint` to leave the home screen, then press `keys`; return the input and screen."""

    async def scenario() -> tuple[str, str]:
        app = VowApp(_STATUS)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press(*"/lint", "enter")
            await app.workers.wait_for_complete()
            await pilot.press(*keys)
            await app.workers.wait_for_complete()
            await pilot.pause(0.2)
            return app.query_one("#prompt", Input).value, _screen_text(app)

    return asyncio.run(scenario())


@pytest.mark.parametrize(
    ("typed", "listed"),
    [
        ("/", ("/doctor", "/doctor --connect", "/lint", "/init", "/trial run")),
        ("/do", ("/doctor", "/doctor --connect")),
        ("/DOCTOR ", ("/doctor --connect",)),
        ("/zzz", ()),
        ("x", ()),
    ],
)
def test_typing_a_slash_lists_the_matching_commands(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, typed: str, listed: tuple[str, ...]
) -> None:
    monkeypatch.chdir(tmp_path)

    _, text = _chat(*typed)

    descriptions = {command.name: command.description for command in COMMANDS}
    for name, description in descriptions.items():
        assert (description in text) is (name in listed)


@pytest.mark.parametrize(
    ("keys", "value"),
    [
        (("tab",), "/doctor"),
        (("down", "tab"), "/doctor --connect"),
        (("up", "tab"), "/trial run"),
    ],
)
def test_arrows_choose_a_command_and_tab_fills_it_in(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, keys: tuple[str, ...], value: str
) -> None:
    monkeypatch.chdir(tmp_path)

    assert _chat("/", *keys)[0] == value


def test_enter_runs_the_selected_command(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    value, text = _chat(*"/do", "enter")

    assert value == ""
    assert f"{art.PROMPT} /doctor" in text or "writable_state" in text
    assert "judge the agent" not in text


def test_escape_closes_the_command_list(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)

    value, text = _chat("/", "escape")

    assert value == "/"
    assert "judge the agent" not in text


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
