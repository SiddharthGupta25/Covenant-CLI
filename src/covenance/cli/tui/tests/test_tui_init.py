"""`/init`: show the plan, ask, then write the same files as `vow init`. Offline."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import Input

from covenance.cli.tui.app import VowApp
from covenance.cli.tui.status import load_home_status
from covenance.services.init_writer import init_project


def _screen_text(app: VowApp) -> str:
    return "\n".join(strip.text for strip in app.screen._compositor.render_strips())


def _drive(root: Path, scenario: Callable[[VowApp, Pilot[None]], Awaitable[None]]) -> None:
    async def run() -> None:
        app = VowApp(load_home_status(root), root=root)
        async with app.run_test(size=(100, 60)) as pilot:
            await scenario(app, pilot)

    asyncio.run(run())


async def _enter(pilot: Pilot[None]) -> None:
    await pilot.press(*"/init", "enter")
    await pilot.pause()


async def _answer(app: VowApp, pilot: Pilot[None], key: str) -> None:
    await pilot.press(key)
    await pilot.pause()
    await app.workers.wait_for_complete()
    await pilot.pause(0.2)


def _files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_a_fresh_folder_is_set_up_after_yes(tmp_path: Path) -> None:
    project, expected = tmp_path / "project", tmp_path / "expected"
    project.mkdir()
    init_project(expected)

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        assert "no project" in _screen_text(app)
        await _enter(pilot)
        assert "create  vow.yaml" in _screen_text(app)
        assert app.query_one("#prompt", Input).disabled
        assert _files(project) == {}

        await _answer(app, pilot, "y")

        text = _screen_text(app)
        assert "created  vow.yaml" in text
        assert "created  .covenance/" in text
        assert "no runs yet" in text  # the status bar now knows the project
        assert not app.query_one("#prompt", Input).disabled

    _drive(project, scenario)

    assert _files(project) == _files(expected)


@pytest.mark.parametrize("key", ["n", "escape"])
def test_declining_writes_nothing(tmp_path: Path, key: str) -> None:
    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _enter(pilot)
        await pilot.press("enter")  # a second Enter does not agree
        await _answer(app, pilot, key)
        assert "Not run." in _screen_text(app)

    _drive(tmp_path, scenario)

    assert list(tmp_path.iterdir()) == []


def test_an_initialised_project_is_not_asked_about(tmp_path: Path) -> None:
    init_project(tmp_path)
    before = _files(tmp_path)

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _enter(pilot)
        text = _screen_text(app)
        assert "skip  vow.yaml" in text
        assert "Nothing to create" in text
        assert not app.query_one("#prompt", Input).disabled

    _drive(tmp_path, scenario)

    assert _files(tmp_path) == before


def test_a_partial_project_keeps_the_existing_file(tmp_path: Path) -> None:
    (tmp_path / "charter.yaml").write_text("mine\n", encoding="utf-8")

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _enter(pilot)
        assert "skip  charter.yaml" in _screen_text(app)
        await _answer(app, pilot, "y")
        text = _screen_text(app)
        assert "skipped  charter.yaml" in text
        assert "created  gate.yaml" in text

    _drive(tmp_path, scenario)

    assert (tmp_path / "charter.yaml").read_text(encoding="utf-8") == "mine\n"


def test_an_unwritable_folder_shows_the_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def refuse(self: Path, *args: object, **kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _enter(pilot)
        with monkeypatch.context() as patch:
            patch.setattr(Path, "mkdir", refuse)
            await _answer(app, pilot, "y")
        text = _screen_text(app)
        assert "cannot write" in text
        assert "Traceback" not in text
        assert app.is_running

    _drive(tmp_path, scenario)
