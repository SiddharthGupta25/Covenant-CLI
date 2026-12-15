"""Acceptance tests for issue #3 (`vow doctor`), run through the real CLI entry point."""

from __future__ import annotations

import json
import os
import socket
import stat
from pathlib import Path
from typing import Any, NoReturn

import pytest

from covenant.cli import app as app_module
from covenant.core.exit_codes import ExitCode
from covenant.services.init_templates import STATE_DIR
from covenant.services.init_writer import init_project

CHECK_NAMES = [
    "python_version",
    "expected_files",
    "versions_declared",
    "adapter_import",
    "writable_state",
]


def _doctor_json(
    root: Path, capsys: pytest.CaptureFixture[str], *extra: str
) -> tuple[int, dict[str, dict[str, str]]]:
    code = app_module.run(["doctor", str(root), "--output", "json", *extra])
    records = json.loads(capsys.readouterr().out)
    return code, {r["name"]: r for r in records}


def test_doctor_healthy_init_project_has_no_fails_only_placeholder_warn(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_project(tmp_path)

    code, checks = _doctor_json(tmp_path, capsys)

    assert code == ExitCode.OK
    statuses = {name: c["status"] for name, c in checks.items()}
    assert statuses.pop("adapter_import") == "warn"
    assert set(statuses.values()) == {"pass"}


def test_doctor_no_vow_yaml_reports_fail_with_init_fix_and_exits_3(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, checks = _doctor_json(tmp_path, capsys)

    assert code == ExitCode.USAGE_ERROR
    assert checks["expected_files"]["status"] == "fail"
    assert "vow init" in checks["expected_files"]["fix"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_doctor_unwritable_state_dir_reports_fail_with_chmod_fix_and_exits_4(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_project(tmp_path)
    state = tmp_path / STATE_DIR
    state.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        code, checks = _doctor_json(tmp_path, capsys)
    finally:
        state.chmod(stat.S_IRWXU)

    assert code == ExitCode.ENVIRONMENT_FAILURE
    assert checks["writable_state"]["status"] == "fail"
    assert "chmod" in checks["writable_state"]["fix"]


def test_doctor_unimportable_adapter_reports_fail_with_fix_and_exits_4(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_project(tmp_path)
    (tmp_path / "vow.yaml").write_text(
        "version: 1\nagent:\n  adapter: python\n  target: ghost.agent:run\n", encoding="utf-8"
    )

    code, checks = _doctor_json(tmp_path, capsys)

    assert code == ExitCode.ENVIRONMENT_FAILURE
    assert checks["adapter_import"]["status"] == "fail"
    assert "ghost.agent" in checks["adapter_import"]["detail"]
    assert "agent.target" in checks["adapter_import"]["fix"]


def test_doctor_json_shape_is_stable(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    init_project(tmp_path)

    app_module.run(["doctor", str(tmp_path), "--output", "json"])
    records: list[dict[str, Any]] = json.loads(capsys.readouterr().out)

    assert [r["name"] for r in records] == CHECK_NAMES
    for record in records:
        assert list(record) == ["name", "status", "detail", "fix"]
        assert all(isinstance(v, str) for v in record.values())
        assert record["status"] in {"pass", "warn", "fail"}
        assert (record["fix"] == "") == (record["status"] == "pass")


@pytest.mark.parametrize("extra", [[], ["--connect"]])
def test_doctor_opens_no_sockets(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    extra: list[str],
) -> None:
    init_project(tmp_path)

    def forbidden(*_args: object, **_kwargs: object) -> NoReturn:
        raise AssertionError("vow doctor attempted network access")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)

    code, _ = _doctor_json(tmp_path, capsys, *extra)

    assert code == ExitCode.OK
