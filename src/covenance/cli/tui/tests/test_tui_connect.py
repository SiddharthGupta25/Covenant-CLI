"""`/doctor --connect`: ask first, then run a stub agent in a separate process. Offline."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import Input

from covenance.cli.tui.app import VowApp
from covenance.cli.tui.connect_run import connect_warning, resolve_trace_path, run_connect
from covenance.cli.tui.results import Report
from covenance.cli.tui.status import HomeStatus
from covenance.services.init_writer import init_project

_STATUS = HomeStatus(project="support-bot", level=None, note="no runs yet")

# Prints on both streams without a newline, and leaves a file to show it was called.
_AGENT = """\
import sys
from pathlib import Path


def run(message: str) -> str:
    Path("called.txt").write_text("yes", encoding="utf-8")
    print("[{ noise from the agent", end="")
    print("secret on stderr", file=sys.stderr)
    return "hello"
"""
_RAISING = "def run(message: str) -> str:\n    raise RuntimeError('agent broke')\n"
_SLOW = """\
import os
import time
from pathlib import Path


def run(message: str) -> str:
    Path("pid.txt").write_text(str(os.getpid()), encoding="utf-8")
    time.sleep(2)
    Path("finished.txt").write_text("yes", encoding="utf-8")
    return "late"
"""


def _project(root: Path, agent: str = _AGENT) -> Path:
    init_project(root)
    (root / "my_agent").mkdir()
    (root / "my_agent" / "__init__.py").write_text("", encoding="utf-8")
    (root / "my_agent" / "app.py").write_text(agent, encoding="utf-8")
    return root


def _connect(root: Path, trace: Path | None = None) -> Report:
    return asyncio.run(run_connect(root, trace, no_color=False))


def _statuses(report: Report) -> dict[str, str]:
    return {item.label: item.status for item in report.items}


def test_agent_output_does_not_break_the_report(tmp_path: Path) -> None:
    before = (os.getcwd(), list(sys.path))

    report = _connect(_project(tmp_path))

    assert _statuses(report)["agent_connect"] == "pass"
    assert (report.summary, report.failed) == ("all checks passed", False)
    assert "secret on stderr" not in str(report)
    assert "in a terminal" not in report.summary
    assert (os.getcwd(), list(sys.path)) == before


def test_the_trace_is_saved_inside_the_project(tmp_path: Path) -> None:
    root = _project(tmp_path)
    target = resolve_trace_path(root, "my trace.jsonl")

    report = _connect(root, target)

    assert report.summary == f"all checks passed\ntrace saved to {target}"
    lines = (tmp_path / "my trace.jsonl").read_text(encoding="utf-8").splitlines()
    assert lines and all(isinstance(json.loads(line), dict) for line in lines)


def test_an_agent_that_raises_is_a_warning(tmp_path: Path) -> None:
    root = _project(tmp_path, _RAISING)

    report = _connect(root)

    assert _statuses(report)["agent_connect"] == "warn"
    assert report.summary.endswith(f'run in a terminal: vow doctor "{root}" --connect')


def test_an_agent_that_cannot_be_imported_fails(tmp_path: Path) -> None:
    root = _project(tmp_path, "raise ImportError('no')\n")

    report = _connect(root, resolve_trace_path(root, "t.jsonl"))

    assert _statuses(report)["agent_connect"] == "fail"
    assert report.failed
    assert "no trace was saved" in report.summary
    assert "in a terminal" in report.summary


def test_bad_config_reports_the_cli_error(tmp_path: Path) -> None:
    (tmp_path / "vow.yaml").write_text("version: [\n", encoding="utf-8")

    report = _connect(tmp_path)

    assert report.failed
    assert "vow.yaml" in report.summary


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("../outside.jsonl", "inside the project folder"),
        (".", "is a folder"),
        ("missing/t.jsonl", "does not exist"),
    ],
)
def test_a_trace_path_that_cannot_be_used_is_refused(
    tmp_path: Path, text: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        resolve_trace_path(tmp_path, text)


def test_an_absolute_trace_path_outside_the_project_is_refused(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()

    with pytest.raises(ValueError, match="inside the project folder"):
        resolve_trace_path(project, str(tmp_path / "t.jsonl"))


def test_the_warning_mentions_an_existing_trace_file(tmp_path: Path) -> None:
    target = tmp_path / "t.jsonl"
    assert "overwritten" not in connect_warning(target)

    target.write_text("", encoding="utf-8")

    assert "overwritten" in connect_warning(target)


def _screen_text(app: VowApp) -> str:
    return "\n".join(strip.text for strip in app.screen._compositor.render_strips())


def _drive(root: Path, scenario: Callable[[VowApp, Pilot[None]], Awaitable[None]]) -> None:
    async def run() -> None:
        app = VowApp(_STATUS, root=root)
        async with app.run_test(size=(80, 24)) as pilot:
            await scenario(app, pilot)

    asyncio.run(run())


async def _ask(app: VowApp, pilot: Pilot[None]) -> None:
    await pilot.press(*"/doctor --connect", "enter")
    await pilot.pause()
    assert app.query_one("#prompt", Input).disabled
    assert "real tools" in _screen_text(app)


@pytest.mark.parametrize("answer", ["n", "escape"])
def test_declining_never_runs_the_agent(tmp_path: Path, answer: str) -> None:
    root = _project(tmp_path)

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _ask(app, pilot)
        await pilot.press("enter")  # a second Enter does not agree
        await pilot.press(answer)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause(0.2)
        assert "Not run." in _screen_text(app)

    _drive(root, scenario)

    assert not (tmp_path / "called.txt").exists()


def test_confirming_runs_the_agent_and_shows_the_row(tmp_path: Path) -> None:
    root = _project(tmp_path)

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _ask(app, pilot)
        await pilot.press("y")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause(0.2)  # lay the report out, then scroll to it
        assert "agent_connect" in _screen_text(app)

    _drive(root, scenario)

    assert (tmp_path / "called.txt").exists()


def test_leaving_stops_the_agent(tmp_path: Path) -> None:
    root = _project(tmp_path, _SLOW)

    async def scenario(app: VowApp, pilot: Pilot[None]) -> None:
        await _ask(app, pilot)
        await pilot.press("y")
        for _ in range(200):
            if (tmp_path / "pid.txt").exists():
                break
            await pilot.pause(0.1)
        assert "running /doctor --connect ..." in _screen_text(app)
        await pilot.press("escape")
        await pilot.pause(4)  # longer than the agent would need to finish

    _drive(root, scenario)

    assert (tmp_path / "pid.txt").exists()
    assert not (tmp_path / "finished.txt").exists()
