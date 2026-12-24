"""Merged tests."""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, NoReturn

import pytest

from covenance.cli import app as app_module
from covenance.core.exit_codes import ExitCode
from covenance.core.mocks import UnmockedToolError
from covenance.services.doctor import (
    CheckResult,
    Status,
    exit_code_for,
    run_checks,
    to_records,
)
from covenance.services.doctor_checks import (
    check_adapter_import,
    check_expected_files,
    check_python_version,
    check_schemas_valid,
    check_writable_state,
    load_vow_config,
)
from covenance.services.init_templates import STATE_DIR
from covenance.services.init_writer import init_project

# --------------------
# test_doctor_result
# --------------------


def _ok() -> CheckResult:
    return CheckResult("ok", Status.PASS, "fine", "")


def _warn() -> CheckResult:
    return CheckResult("warn", Status.WARN, "meh", "tidy up")


def _fail() -> CheckResult:
    return CheckResult("bad", Status.FAIL, "broken", "fix it")


def test_run_checks_keeps_order_of_checks() -> None:
    results = run_checks([_ok, _warn, _fail])

    assert [r.name for r in results] == ["ok", "warn", "bad"]


def test_run_checks_empty_list_returns_empty_tuple() -> None:
    assert run_checks([]) == ()


def test_run_checks_raising_check_becomes_fail_with_fix() -> None:
    def boom() -> CheckResult:
        raise OSError("disk gone")

    (result,) = run_checks([boom])

    assert result.status is Status.FAIL
    assert "disk gone" in result.detail
    assert result.fix


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        ((), ExitCode.OK),
        ((_ok(),), ExitCode.OK),
        ((_ok(), _warn()), ExitCode.OK),
        ((_ok(), _fail()), ExitCode.ENVIRONMENT_FAILURE),
    ],
)
def test_exit_code_for_maps_statuses(results: tuple[CheckResult, ...], expected: ExitCode) -> None:
    assert exit_code_for(results) is expected


def test_to_records_has_stable_keys_and_string_status() -> None:
    records = to_records((_warn(),))

    assert records == [{"name": "warn", "status": "warn", "detail": "meh", "fix": "tidy up"}]


# --------------------
# test_doctor_checks
# --------------------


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


def test_check_schemas_valid_healthy_project_passes(project: Path) -> None:
    assert check_schemas_valid(project).status is Status.PASS


def test_check_schemas_valid_missing_version_fails_naming_file(project: Path) -> None:
    (project / "gate.yaml").write_text("parameters: {}\n", encoding="utf-8")

    result = check_schemas_valid(project)

    assert result.status is Status.FAIL
    assert "gate.yaml" in result.detail
    assert "version" in result.fix


def test_check_schemas_valid_invalid_yaml_fails(project: Path) -> None:
    (project / "charter.yaml").write_text("a: [unclosed\n", encoding="utf-8")

    result = check_schemas_valid(project)

    assert result.status is Status.FAIL
    assert "charter.yaml" in result.detail


def test_check_schemas_valid_custom_tag_is_rejected_not_executed(project: Path) -> None:
    (project / "cases" / "evil.yaml").write_text(
        "version: 1\nx: !!python/object/apply:os.getcwd []\n"
    )

    result = check_schemas_valid(project)

    assert result.status is Status.FAIL


def test_check_schemas_valid_no_files_skips_without_failing(tmp_path: Path) -> None:
    assert check_schemas_valid(tmp_path).status is Status.PASS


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


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX directory permissions"
)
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


# --------------------
# test_doctor_cmd
# --------------------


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
        "schemas_valid",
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


def test_doctor_connect_working_agent_adds_passing_row(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_project(tmp_path)
    (tmp_path / "myagent.py").write_text("def run(m, s):\n    return 'hi'\n", encoding="utf-8")
    _set_target(tmp_path, "python", "myagent:run")

    code, out, _ = _doctor(capsys, str(tmp_path), "--connect", "--output", "json")

    rows = {r["name"]: r for r in json.loads(out)}
    assert code == ExitCode.OK
    assert rows["agent_connect"]["status"] == "pass"


@pytest.mark.parametrize("extra", ["", "def run(m, s):\n    raise RuntimeError('x')\n"])
def test_doctor_connect_unrunnable_agent_exits_4_without_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: str
) -> None:
    init_project(tmp_path)
    if extra:
        (tmp_path / "myagent.py").write_text(
            "def run(a, b, c):\n    return 'hi'\n", encoding="utf-8"
        )
    _set_target(tmp_path, "python", "myagent:run")

    code, out, err = _doctor(capsys, str(tmp_path), "--connect", "--output", "json")

    assert code == ExitCode.ENVIRONMENT_FAILURE
    assert "Traceback" not in out + err
    assert [r for r in json.loads(out) if r["name"] == "agent_connect"][0]["status"] == "fail"


_TOOL_AGENT = """\
from covenance import tool

@tool(changes_state={flag}, name="payments.charge")
def charge(amount):
    return amount

def run(message, session):
    open("ran.txt", "w").write("yes")
    return "hi"
"""


def _tool_project(root: Path, *, code_flag: bool, yaml_flag: bool | None) -> None:
    init_project(root)
    (root / "myagent.py").write_text(_TOOL_AGENT.format(flag=code_flag), encoding="utf-8")
    tools = (
        ""
        if yaml_flag is None
        else f"tools:\n  payments.charge:\n    changes_state: {str(yaml_flag).lower()}\n"
    )
    (root / "vow.yaml").write_text(
        f"version: 1\nagent:\n  adapter: python\n  target: myagent:run\n{tools}", encoding="utf-8"
    )


def test_doctor_connect_tool_conflicting_with_vow_yaml_exits_3_with_location(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _tool_project(tmp_path, code_flag=True, yaml_flag=False)

    code, out, err = _doctor(capsys, str(tmp_path), "--connect", "--output", "json")

    row = next(r for r in json.loads(out) if r["name"] == "agent_connect")
    assert code == ExitCode.USAGE_ERROR
    assert row["status"] == "fail"
    assert "vow.yaml:7" in row["detail"]
    assert "payments.charge" in row["detail"]
    assert "[tools.payments.charge.changes_state]" in err
    assert "Traceback" not in out + err


def test_doctor_connect_conflicting_tool_is_rejected_before_the_agent_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _tool_project(tmp_path, code_flag=True, yaml_flag=False)

    _doctor(capsys, str(tmp_path), "--connect", "--output", "json")

    assert not (tmp_path / "ran.txt").exists()


@pytest.mark.parametrize(
    ("code_flag", "yaml_flag"),
    [(True, True), (False, False), (True, None)],
    ids=["agree-true", "agree-false", "yaml-silent"],
)
def test_doctor_connect_tool_agreeing_or_undeclared_in_yaml_passes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    code_flag: bool,
    yaml_flag: bool | None,
) -> None:
    _tool_project(tmp_path, code_flag=code_flag, yaml_flag=yaml_flag)

    code, out, _ = _doctor(capsys, str(tmp_path), "--connect", "--output", "json")

    rows = {r["name"]: r for r in json.loads(out)}
    assert code == ExitCode.OK
    assert rows["agent_connect"]["status"] == "pass"
    assert (tmp_path / "ran.txt").exists()


def test_doctor_connect_run_failure_exits_4_without_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    init_project(tmp_path)

    def fail(root: Path) -> None:
        raise UnmockedToolError("payments.charge")

    monkeypatch.setattr("covenance.services.connect.connect_agent", fail)

    code, out, err = _doctor(capsys, str(tmp_path), "--connect", "--output", "json")

    row = next(r for r in json.loads(out) if r["name"] == "agent_connect")
    assert code == ExitCode.ENVIRONMENT_FAILURE
    assert row["status"] == "fail"
    assert "payments.charge" in row["detail"]
    assert "Traceback" not in out + err


def test_doctor_table_output_shows_fix_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = _doctor(capsys, str(tmp_path), "--no-color")

    assert code == ExitCode.USAGE_ERROR
    assert "fail" in out
    assert "fix: Run `vow init`" in out


# --------------------
# test_doctor_acceptance
# --------------------

CHECK_NAMES = [
    "python_version",
    "expected_files",
    "schemas_valid",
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


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX directory permissions"
)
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
    (tmp_path / "myagent.py").write_text("def run(m, s):\n    return 'hi'\n", encoding="utf-8")
    _set_target(tmp_path, "python", "myagent:run")

    def forbidden(*_args: object, **_kwargs: object) -> NoReturn:
        raise AssertionError("vow doctor attempted network access")

    if not extra:  # the event loop behind --connect opens a local socketpair on Windows
        monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)

    code, _ = _doctor_json(tmp_path, capsys, *extra)

    assert code == ExitCode.OK


def test_doctor_connect_trace_out_writes_jsonl_trace(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_project(tmp_path)
    (tmp_path / "myagent.py").write_text("def run(m, s):\n    return 'hi'\n", encoding="utf-8")
    _set_target(tmp_path, "python", "myagent:run")
    target = tmp_path / "trace.jsonl"

    code, out, _ = _doctor(
        capsys, str(tmp_path), "--connect", "--trace-out", str(target), "--output", "json"
    )

    lines = target.read_text(encoding="utf-8").splitlines()
    kinds = [json.loads(line)["type"] for line in lines]
    assert code == ExitCode.OK
    assert kinds == ["message", "message", "summary"]
    assert json.loads(out)  # stdout still carries only the doctor rows


def test_doctor_trace_out_without_connect_exits_3(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    init_project(tmp_path)

    code, out, err = _doctor(capsys, str(tmp_path), "--trace-out", str(tmp_path / "t.jsonl"))

    assert code == ExitCode.USAGE_ERROR
    assert out == ""
    assert "--connect" in err
    assert not (tmp_path / "t.jsonl").exists()


def test_connect_json_stdout_holds_only_the_report_when_the_agent_prints(tmp_path: Path) -> None:
    (tmp_path / "vow.yaml").write_text(
        "version: 1\nagent: {adapter: python, target: 'noisy:run'}\n", encoding="utf-8"
    )
    (tmp_path / "noisy.py").write_text(
        "import os\n\n\ndef run(message):\n    print('noise', end='')\n"
        "    os.write(1, b'[{')\n    return 'hi'\n",
        encoding="utf-8",
    )
    command = "from covenance.cli.app import main; main()"

    done = subprocess.run(
        [
            sys.executable,
            "-c",
            command,
            "doctor",
            str(tmp_path),
            "--connect",
            "--output",
            "json",
            "--quiet",
        ],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )

    rows = json.loads(done.stdout)
    assert [row["status"] for row in rows if row["name"] == "agent_connect"] == ["pass"]
    assert "noise" in done.stderr
