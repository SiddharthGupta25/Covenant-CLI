"""Running a command from the input box, on an 80x24 terminal."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import Input

from covenance.cli.tui import transcript
from covenance.cli.tui.app import VowApp
from covenance.cli.tui.commands import Command
from covenance.cli.tui.results import Item, Report
from covenance.cli.tui.status import HomeStatus
from covenance.cli.tui.transcript import Transcript
from covenance.services.init_writer import init_project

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
    await pilot.pause(0.2)  # lay the report out, then scroll to it


@pytest.mark.parametrize(
    ("command", "expected"),
    [("/doctor", "all checks passed"), ("/lint", "no problems found")],
)
def test_a_command_shows_its_report_between_the_header_and_the_input(
    tmp_path: Path, command: str, expected: str
) -> None:
    init_project(tmp_path)

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _run(app, pilot, command)
        text = _screen_text(app)
        assert expected in text
        assert "C O V E N A N T" in text
        for _ in range(10):
            await pilot.press("pageup")
        await pilot.pause()
        assert f"❯ {command}" in _screen_text(app)

        box = app.query_one("#prompt", Input)
        assert (box.value, box.has_focus) == ("", True)
        assert "undecided is never a pass." in _screen_text(app)

    _drive(tmp_path, scenario)


def test_a_long_report_scrolls_with_the_keyboard(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    items = tuple(Item(f"item-{n}", "fail", "detail", "fix") for n in range(40))
    monkeypatch.setattr(
        transcript, "build_report", lambda command, root: Report("/lint", items, "the end", True)
    )

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _run(app, pilot, "/lint")
        assert "the end" in _screen_text(app)
        assert "item-0" not in _screen_text(app)

        for _ in range(40):
            await pilot.press("pageup")
        await pilot.pause()

        assert "item-0" in _screen_text(app)
        assert "the end" not in _screen_text(app)
        assert "C O V E N A N T" in _screen_text(app)

        await pilot.press("pagedown")
        await pilot.pause()
        assert "item-0" not in _screen_text(app)

    _drive(tmp_path, scenario)


def test_cancelling_a_running_command_drops_its_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    release = threading.Event()

    def slow(command: Command, root: Path) -> Report:
        release.wait(timeout=10)
        return Report(command.name, (), "too late", False)

    monkeypatch.setattr(transcript, "build_report", slow)

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        try:
            await pilot.press(*"/lint", "enter")
            await pilot.pause()
            assert "running /lint ..." in _screen_text(app)

            await pilot.press(*"/doctor", "enter")
            await pilot.pause()
            assert "/lint is still running." in _screen_text(app)

            await pilot.press("escape")
            await pilot.pause()
            assert "/lint cancelled." in _screen_text(app)
        finally:
            release.set()
        await pilot.pause(0.1)

        assert "too late" not in _screen_text(app)

    _drive(tmp_path, scenario)


def test_earlier_output_stays_after_the_next_command(tmp_path: Path) -> None:
    init_project(tmp_path)

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await pilot.resize_terminal(100, 60)
        await _run(app, pilot, "/lint")
        await _run(app, pilot, "/doctor")

        text = _screen_text(app)
        assert "no problems found" in text
        assert "all checks passed" in text
        assert len(app.query(Transcript)) == 1

    _drive(tmp_path, scenario)
