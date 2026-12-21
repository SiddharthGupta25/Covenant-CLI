"""Running a command from the input box, on an 80x24 terminal."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from textual.containers import VerticalScroll
from textual.pilot import Pilot
from textual.widgets import Input

from covenant.cli.tui import screens
from covenant.cli.tui.app import VowApp
from covenant.cli.tui.commands import Command
from covenant.cli.tui.results import Item, Report
from covenant.cli.tui.screens import ResultScreen
from covenant.cli.tui.status import HomeStatus
from covenant.services.init_writer import init_project

_STATUS = HomeStatus(project="support-bot", level=None, note="no runs yet")


def _screen_text(app: VowApp) -> str:
    return "\n".join(strip.text for strip in app.screen._compositor.render_strips())


def _drive(root: Path, scenario: Callable[[VowApp, Pilot[None]], Awaitable[None]]) -> None:
    async def run() -> None:
        app = VowApp(_STATUS, root=root)
        async with app.run_test(size=(80, 24)) as pilot:
            await scenario(app, pilot)

    asyncio.run(run())


async def _run(app: VowApp, pilot: Pilot[None], command: str) -> None:
    await pilot.press(*command, "enter")
    await pilot.pause()
    await app.workers.wait_for_complete()
    await pilot.pause()


@pytest.mark.parametrize(
    ("command", "expected"),
    [("/doctor", "all checks passed"), ("/lint", "no problems found")],
)
def test_a_command_shows_its_report_and_esc_goes_home(
    tmp_path: Path, command: str, expected: str
) -> None:
    init_project(tmp_path)

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _run(app, pilot, command)
        scroll = app.screen.query_one("#result", VerticalScroll)
        scroll.scroll_end(animate=False)
        await pilot.pause()
        assert expected in _screen_text(app)
        assert "esc home" in _screen_text(app)

        await pilot.press("escape")
        await pilot.pause()

        box = app.query_one("#prompt", Input)
        assert (box.value, box.has_focus) == ("", True)
        assert "undecided is never a pass." in _screen_text(app)

    _drive(tmp_path, scenario)


def test_a_long_report_scrolls_with_the_keyboard(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    items = tuple(Item(f"item-{n}", "fail", "detail", "fix") for n in range(40))
    monkeypatch.setattr(
        screens, "build_report", lambda command, root: Report("/lint", items, "the end", True)
    )

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _run(app, pilot, "/lint")
        assert "item-0" in _screen_text(app)
        assert "the end" not in _screen_text(app)

        await pilot.press("end")
        await pilot.wait_for_animation()

        assert "the end" in _screen_text(app)

    _drive(tmp_path, scenario)


def test_leaving_a_running_command_drops_its_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    release = threading.Event()

    def slow(command: Command, root: Path) -> Report:
        release.wait(timeout=10)
        return Report(command.name, (), "too late", False)

    monkeypatch.setattr(screens, "build_report", slow)

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        try:
            await pilot.press(*"/lint", "enter")
            await pilot.pause()
            assert "running /lint ..." in _screen_text(app)

            await pilot.press("escape")
            await pilot.pause()
            assert not isinstance(app.screen, ResultScreen)
        finally:
            release.set()
        await pilot.pause(0.1)

        assert not isinstance(app.screen, ResultScreen)
        assert "too late" not in _screen_text(app)

    _drive(tmp_path, scenario)


def test_the_home_screen_follows_a_resize_made_on_a_result(tmp_path: Path) -> None:
    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _run(app, pilot, "/lint")
        await pilot.resize_terminal(120, 45)
        await pilot.pause()

        await pilot.press("escape")
        await pilot.pause()

        assert not app.screen.has_class("compact")

    _drive(tmp_path, scenario)
