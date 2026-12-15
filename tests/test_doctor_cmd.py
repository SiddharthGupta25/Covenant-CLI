"""CLI tests for `vow doctor`: output shape, exit codes and the --connect stub."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from covenant.cli import app as app_module
from covenant.core.exit_codes import ExitCode
from covenant.services.init_writer import init_project


def _doctor(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = app_module.run(["doctor", *args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_doctor_json_records_have_stable_keys(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_project(tmp_path)

    code, out, _ = _doctor(capsys, str(tmp_path), "--output", "json")

    records = json.loads(out)
    assert code == ExitCode.OK
    assert [set(r) for r in records] == [{"name", "status", "detail", "fix"}] * len(records)
    assert [r["name"] for r in records] == [
        "python_version",
        "expected_files",
        "versions_declared",
        "adapter_import",
        "writable_state",
    ]


def test_doctor_fresh_init_project_has_no_fails_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_project(tmp_path)

    code, out, _ = _doctor(capsys, str(tmp_path), "--output", "json")

    assert code == ExitCode.OK
    assert "fail" not in {r["status"] for r in json.loads(out)}


def test_doctor_yaml_output_is_a_list(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    init_project(tmp_path)

    _, out, _ = _doctor(capsys, str(tmp_path), "--output", "yaml")

    assert out.startswith("- name: python_version")


def test_doctor_missing_vow_yaml_exits_usage_error_but_still_reports(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = _doctor(capsys, str(tmp_path), "--output", "json")

    assert code == ExitCode.USAGE_ERROR
    assert any(r["name"] == "expected_files" and r["status"] == "fail" for r in json.loads(out))
    assert "vow.yaml not found" in err


def test_doctor_invalid_vow_yaml_exits_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_project(tmp_path)
    (tmp_path / "vow.yaml").write_text("a: [unclosed\n", encoding="utf-8")

    code, _, err = _doctor(capsys, str(tmp_path), "--output", "json")

    assert code == ExitCode.USAGE_ERROR
    assert "not valid YAML" in err


def test_doctor_other_fail_exits_environment_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_project(tmp_path)
    (tmp_path / "charter.yaml").unlink()

    code, _, _ = _doctor(capsys, str(tmp_path), "--output", "json")

    assert code == ExitCode.ENVIRONMENT_FAILURE


def test_doctor_path_not_a_directory_exits_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = _doctor(capsys, str(tmp_path / "nope"))

    assert code == ExitCode.USAGE_ERROR
    assert out == ""
    assert "directory" in err


def test_doctor_connect_is_accepted_and_notes_stub_on_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_project(tmp_path)

    code, out, err = _doctor(capsys, str(tmp_path), "--connect", "--output", "json")

    assert code == ExitCode.OK
    json.loads(out)  # stdout stays machine-readable
    assert "--connect" in err


def test_doctor_table_output_shows_fix_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = _doctor(capsys, str(tmp_path), "--no-color")

    assert code == ExitCode.USAGE_ERROR
    assert "fail" in out
    assert "fix: Run `vow init`" in out
