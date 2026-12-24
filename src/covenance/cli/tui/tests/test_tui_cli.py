"""`vow tui`: when it refuses to start, and what it starts with."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from covenance.cli import tui_cmd
from covenance.cli.app import run
from covenance.cli.tui.app import VowApp


@pytest.fixture
def launched(monkeypatch: pytest.MonkeyPatch) -> list[VowApp]:
    """Pretend there is a terminal and record the app instead of running it."""
    apps: list[VowApp] = []
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(tui_cmd, "_has_terminal", lambda: True)
    monkeypatch.setattr(VowApp, "run", lambda self: apps.append(self))
    return apps


def test_tui_starts_the_app_and_exits_zero(
    tmp_path: Path, launched: list[VowApp], capsys: pytest.CaptureFixture[str]
) -> None:
    code = run(["tui", str(tmp_path)])

    assert code == 0
    assert len(launched) == 1
    assert capsys.readouterr().out == ""


def test_tui_passes_no_color_to_the_app(tmp_path: Path, launched: list[VowApp]) -> None:
    run(["tui", str(tmp_path), "--no-color"])

    assert launched[0].no_color


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--output", "json"], "no json or yaml output"),
        (["--output", "yaml"], "no json or yaml output"),
        (["missing-folder"], "is not a directory"),
    ],
)
def test_tui_bad_request_exits_three(
    launched: list[VowApp],
    capsys: pytest.CaptureFixture[str],
    extra: list[str],
    message: str,
) -> None:
    code = run(["tui", *extra])

    captured = capsys.readouterr()
    assert (code, captured.out, launched) == (3, "", [])
    assert message in " ".join(captured.err.split())


def test_tui_without_a_terminal_exits_three(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run(["tui", str(tmp_path)])  # pytest's streams are not a terminal

    captured = capsys.readouterr()
    assert (code, captured.out) == (3, "")
    assert "interactive terminal" in captured.err


def test_tui_without_textual_says_how_to_install_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in list(sys.modules):
        if name.startswith("textual.") or name == "covenance.cli.tui.app":
            monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "textual", None)  # makes `import textual` fail

    code = run(["tui", str(tmp_path)])

    captured = capsys.readouterr()
    assert (code, captured.out) == (3, "")
    assert "uv sync --extra tui" in " ".join(captured.err.split())


def test_other_commands_do_not_import_textual(tmp_path: Path) -> None:
    script = (
        "import sys\n"
        "from covenance.cli.app import run\n"
        "run(['doctor', sys.argv[1], '--quiet'])\n"
        "sys.exit('textual' in sys.modules)\n"
    )

    done = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)], capture_output=True, check=False
    )

    assert done.returncode == 0
