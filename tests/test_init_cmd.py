"""CLI tests for `vow init`, covering the issue #2 acceptance criteria."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from vowlatch.cli import app as app_module
from vowlatch.core.exit_codes import ExitCode
from vowlatch.services.init_templates import TEMPLATES

EXPECTED_FILES = set(TEMPLATES)


def _run_json(path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, object]]:
    code = app_module.run(["init", str(path), "--output", "json"])
    return code, json.loads(capsys.readouterr().out)


def test_init_fresh_directory_json_lists_all_created(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, data = _run_json(tmp_path, capsys)

    assert code == ExitCode.OK
    assert set(data["created"]) == EXPECTED_FILES | {".vowlatch/"}  # type: ignore[call-overload]
    assert data["skipped"] == []


def test_init_second_run_json_lists_only_skipped_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _run_json(tmp_path, capsys)

    code, data = _run_json(tmp_path, capsys)

    assert code == ExitCode.OK
    assert data["created"] == []
    assert len(data["skipped"]) == len(EXPECTED_FILES) + 1  # type: ignore[arg-type]


def test_init_partial_directory_creates_only_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "gate.yaml").write_text("version: 1\n", encoding="utf-8")

    _, data = _run_json(tmp_path, capsys)

    assert data["skipped"] == ["gate.yaml"]
    assert "gate.yaml" not in data["created"]  # type: ignore[operator]


def test_init_table_output_shows_path_and_action(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = app_module.run(["init", str(tmp_path), "--no-color"])

    out = capsys.readouterr().out
    assert code == ExitCode.OK
    assert "vow.yaml" in out
    assert "created" in out


def test_init_defaults_to_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    code = app_module.run(["init", "--quiet"])

    assert code == ExitCode.OK
    assert (tmp_path / "vow.yaml").is_file()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_init_read_only_directory_exits_environment_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tmp_path.chmod(0o500)
    try:
        code = app_module.run(["init", str(tmp_path)])
    finally:
        tmp_path.chmod(0o700)

    assert code == ExitCode.ENVIRONMENT_FAILURE
    assert "cannot write" in capsys.readouterr().err


def test_init_edited_file_keeps_edits_and_is_reported_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _run_json(tmp_path, capsys)
    (tmp_path / "charter.yaml").write_text("version: 1\nmine: true\n", encoding="utf-8")

    code, data = _run_json(tmp_path, capsys)

    assert code == ExitCode.OK
    assert "charter.yaml" in data["skipped"]  # type: ignore[operator]
    assert (tmp_path / "charter.yaml").read_text(encoding="utf-8") == "version: 1\nmine: true\n"


def test_init_path_is_a_file_exits_environment_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "afile"
    target.write_text("x", encoding="utf-8")

    code = app_module.run(["init", str(target)])

    assert code == ExitCode.ENVIRONMENT_FAILURE
    assert "cannot write" in capsys.readouterr().err


# Live redraws erase the previous frame; a static banner never emits this sequence.
_ERASE_LINE = "\x1b[2K"


def test_init_first_run_on_terminal_plays_animated_banner(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fake_terminal: None
) -> None:
    app_module.run(["init", str(tmp_path)])

    err = capsys.readouterr().err
    assert _ERASE_LINE in err
    assert "Test AI agents" in err


def test_init_rerun_on_terminal_shows_static_banner(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], fake_terminal: None
) -> None:
    app_module.run(["init", str(tmp_path)])
    capsys.readouterr()

    app_module.run(["init", str(tmp_path)])

    err = capsys.readouterr().err
    assert _ERASE_LINE not in err
    assert "Test AI agents" in err
