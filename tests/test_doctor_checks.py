"""Unit tests for the individual doctor checks, using real temp projects."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from covenant.services.doctor import Status
from covenant.services.doctor_checks import (
    check_adapter_import,
    check_expected_files,
    check_python_version,
    check_versions_declared,
    check_writable_state,
    load_vow_config,
)
from covenant.services.init_templates import STATE_DIR
from covenant.services.init_writer import init_project


@pytest.fixture
def project(tmp_path: Path) -> Path:
    init_project(tmp_path)
    return tmp_path


def _set_target(root: Path, adapter: str, target: str) -> None:
    (root / "vow.yaml").write_text(
        f"version: 1\nagent:\n  adapter: {adapter}\n  target: {target}\n", encoding="utf-8"
    )


# --- python version ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("version", "status"),
    [((3, 11, 0), Status.PASS), ((3, 13, 2), Status.PASS), ((3, 10, 9), Status.FAIL)],
)
def test_check_python_version_boundary(version: tuple[int, int, int], status: Status) -> None:
    result = check_python_version(version)

    assert result.status is status
    assert (result.fix != "") == (status is Status.FAIL)
    assert "3.11" in result.fix or status is Status.PASS


# --- expected files ----------------------------------------------------------------


def test_check_expected_files_healthy_project_passes(project: Path) -> None:
    assert check_expected_files(project).status is Status.PASS


def test_check_expected_files_no_vow_yaml_fails_with_init_fix(tmp_path: Path) -> None:
    result = check_expected_files(tmp_path)

    assert result.status is Status.FAIL
    assert "vow.yaml" in result.detail
    assert "vow init" in result.fix


def test_check_expected_files_missing_charter_fails(project: Path) -> None:
    (project / "charter.yaml").unlink()

    result = check_expected_files(project)

    assert result.status is Status.FAIL
    assert "charter.yaml" in result.detail


@pytest.mark.parametrize("missing", ["gate.yaml", "cases/example.yaml"])
def test_check_expected_files_missing_optional_only_warns(project: Path, missing: str) -> None:
    (project / missing).unlink()

    result = check_expected_files(project)

    assert result.status is Status.WARN
    assert result.fix


# --- versions declared -------------------------------------------------------------


def test_check_versions_declared_healthy_project_passes(project: Path) -> None:
    assert check_versions_declared(project).status is Status.PASS


def test_check_versions_declared_missing_version_fails_naming_file(project: Path) -> None:
    (project / "gate.yaml").write_text("parameters: {}\n", encoding="utf-8")

    result = check_versions_declared(project)

    assert result.status is Status.FAIL
    assert "gate.yaml" in result.detail
    assert "version" in result.fix


def test_check_versions_declared_invalid_yaml_fails(project: Path) -> None:
    (project / "charter.yaml").write_text("a: [unclosed\n", encoding="utf-8")

    result = check_versions_declared(project)

    assert result.status is Status.FAIL
    assert "charter.yaml" in result.detail


def test_check_versions_declared_custom_tag_is_rejected_not_executed(project: Path) -> None:
    (project / "cases" / "evil.yaml").write_text(
        "version: 1\nx: !!python/object/apply:os.getcwd []\n"
    )

    result = check_versions_declared(project)

    assert result.status is Status.FAIL


def test_check_versions_declared_no_files_skips_without_failing(tmp_path: Path) -> None:
    assert check_versions_declared(tmp_path).status is Status.PASS


# --- adapter import ----------------------------------------------------------------


def test_check_adapter_import_default_placeholder_warns(project: Path) -> None:
    result = check_adapter_import(project)

    assert result.status is Status.WARN
    assert "my_agent" in result.detail
    assert "vow.yaml" in result.fix


def test_check_adapter_import_existing_module_and_function_passes(project: Path) -> None:
    (project / "bot.py").write_text("def run(msg):\n    return msg\n", encoding="utf-8")
    _set_target(project, "python", "bot:run")

    assert check_adapter_import(project).status is Status.PASS


def test_check_adapter_import_package_module_passes(project: Path) -> None:
    pkg = project / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "app.py").write_text("def run(m):\n    return m\n", encoding="utf-8")
    _set_target(project, "python", "pkg.app:run")

    assert check_adapter_import(project).status is Status.PASS


def test_check_adapter_import_missing_module_fails_with_fix(project: Path) -> None:
    _set_target(project, "python", "nope.missing:run")

    result = check_adapter_import(project)

    assert result.status is Status.FAIL
    assert "nope.missing" in result.detail
    assert result.fix


def test_check_adapter_import_does_not_execute_module(project: Path) -> None:
    marker = project / "ran.txt"
    (project / "evil.py").write_text(
        f"open({str(marker)!r}, 'w').write('x')\ndef run(m):\n    return m\n", encoding="utf-8"
    )
    _set_target(project, "python", "evil:run")

    check_adapter_import(project)

    assert not marker.exists()


def test_check_adapter_import_malformed_target_fails(project: Path) -> None:
    _set_target(project, "python", "no-colon-here")

    result = check_adapter_import(project)

    assert result.status is Status.FAIL
    assert "module:function" in result.fix


def test_check_adapter_import_missing_function_fails(project: Path) -> None:
    (project / "bot.py").write_text("x = 1\n", encoding="utf-8")
    _set_target(project, "python", "bot:run")

    result = check_adapter_import(project)

    assert result.status is Status.FAIL
    assert "run" in result.detail


@pytest.mark.parametrize("adapter", ["http", "command"])
def test_check_adapter_import_non_python_adapter_passes(project: Path, adapter: str) -> None:
    _set_target(project, adapter, "whatever")

    assert check_adapter_import(project).status is Status.PASS


def test_check_adapter_import_no_vow_yaml_fails(tmp_path: Path) -> None:
    assert check_adapter_import(tmp_path).status is Status.FAIL


# --- writable state ----------------------------------------------------------------


def test_check_writable_state_healthy_project_passes(project: Path) -> None:
    result = check_writable_state(project)

    assert result.status is Status.PASS
    assert list((project / STATE_DIR).iterdir()) == []  # probe file cleaned up


def test_check_writable_state_missing_dir_warns(tmp_path: Path) -> None:
    result = check_writable_state(tmp_path)

    assert result.status is Status.WARN
    assert "vow init" in result.fix


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_check_writable_state_readonly_dir_fails_with_fix(project: Path) -> None:
    state = project / STATE_DIR
    state.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        result = check_writable_state(project)
    finally:
        state.chmod(stat.S_IRWXU)

    assert result.status is Status.FAIL
    assert "chmod" in result.fix


# --- config loading ----------------------------------------------------------------


def test_load_vow_config_returns_mapping(project: Path) -> None:
    config = load_vow_config(project)

    assert config is not None
    assert config["version"] == 1


def test_load_vow_config_missing_returns_none(tmp_path: Path) -> None:
    assert load_vow_config(tmp_path) is None
