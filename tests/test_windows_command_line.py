"""Command lines that Windows treats differently: `*` patterns and redirected input."""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path

import pytest

from covenance.cli import app
from covenance.cli.terminal import is_terminal


def _project(root: Path) -> None:
    files = {
        "vow.yaml": "version: 1\nagent: {adapter: python, target: 'bot:run'}\n",
        "charter.yaml": (
            "version: 1\nagent: bot\npromises:\n"
            "  - id: polite\n    kind: must\n    text: Say please.\n"
            "    check: {type: contains, value: please}\n"
        ),
        "bot.py": "def run(message):\n    return 'please'\n",
        "cases/many-a.yaml": "version: 1\nid: many-a\ntests: [polite]\ninput: hi\nmocks: {}\n",
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


@pytest.mark.parametrize(
    "pattern", ["cases/many*", "cases/many*.yaml", "cases\\many*", "./cases/many-a.yaml", "*many*"]
)
def test_run_file_pattern_from_command_line_selects_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pattern: str
) -> None:
    # Arrange: read the arguments from `sys.argv`, as the `vow` script does.
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["vow", "trial", "run", "--file", pattern, "--quiet"])

    # Act
    code = app.run()

    # Assert
    assert code == 0


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows shells leave `~` unexpanded")
def test_run_home_relative_path_on_windows_is_expanded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["vow", "init", "~/proj", "--quiet"])

    code = app.run()

    assert code == 0
    assert (tmp_path / "proj" / "vow.yaml").is_file()


def test_is_terminal_null_device_is_false() -> None:
    with open(os.devnull, encoding="utf-8") as stream:
        assert is_terminal(stream) is False


@pytest.mark.parametrize("answer", [True, False])
def test_is_terminal_stream_without_handle_follows_isatty(answer: bool) -> None:
    class Stream(io.StringIO):
        def isatty(self) -> bool:
            return answer

    assert is_terminal(Stream()) is answer
