"""`vow config show` through the process entry point."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from covenance.cli import app

SECRET = "sk-very-secret-value"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "vow.yaml").write_text(
        "version: 1\nagent: {adapter: python, target: 'app:run'}\n"
        "limits: {max_steps: 10}\njudge: {api_key: 'env:MY_KEY'}\n",
        encoding="utf-8",
        newline="\n",
    )
    monkeypatch.setenv("MY_KEY", SECRET)
    monkeypatch.setenv("COVENANCE_LIMITS_MAX_SECONDS", "30")
    monkeypatch.setenv("COLUMNS", "200")
    return tmp_path


def test_config_show_table_lists_values_and_sources(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = app.run(["config", "show", str(project), "--no-color"])

    out = capsys.readouterr().out
    lines = {line.split()[0]: line.split()[1:] for line in out.splitlines() if line.strip()}
    assert code == 0
    assert lines["Setting"] == ["Value", "Source", "Note"]
    assert lines["limits.max_steps"] == ["10", "vow.yaml"]
    assert lines["limits.max_seconds"] == ["30.0", "env", "COVENANCE_LIMITS_MAX_SECONDS"]
    assert lines["judge.enabled"] == ["false", "default", "not", "used", "yet"]
    assert lines["judge.api_key"] == ["env:MY_KEY", "(set)", "vow.yaml", "not", "used", "yet"]
    assert "\x1b" not in out


@pytest.mark.parametrize("fmt", ["json", "yaml"])
def test_config_show_machine_output_has_rows_and_no_secret(
    project: Path, capsys: pytest.CaptureFixture[str], fmt: str
) -> None:
    code = app.run(["config", "show", str(project), "-o", fmt, "--verbose"])

    captured = capsys.readouterr()
    rows = json.loads(captured.out) if fmt == "json" else YAML(typ="safe").load(captured.out)
    assert code == 0
    assert {"setting": "limits.max_steps", "value": 10, "source": "vow.yaml", "note": ""} in rows
    assert SECRET not in captured.out + captured.err


@pytest.mark.parametrize("fmt", ["table", "json", "yaml"])
def test_config_show_secret_never_in_any_format(
    project: Path, capsys: pytest.CaptureFixture[str], fmt: str
) -> None:
    app.run(["config", "show", str(project), "-o", fmt, "--verbose"])

    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err


def test_config_show_path_defaults_to_current_directory(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project)

    assert app.run(["config", "show", "--quiet"]) == 0


@pytest.mark.parametrize(
    ("variable", "value"),
    [("COVENANCE_LIMITS_MAX_STEPS", "many"), ("COVENANCE_LIMITS_MAX_STEPS", "0")],
)
def test_config_show_bad_environment_value_exits_3(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variable: str,
    value: str,
) -> None:
    monkeypatch.setenv(variable, value)

    code = app.run(["config", "show", str(project)])

    captured = capsys.readouterr()
    assert code == 3
    assert variable in captured.err
    assert captured.out == ""


@pytest.mark.parametrize("name", ["", "missing"])
def test_config_show_without_project_exits_3(tmp_path: Path, name: str) -> None:
    assert app.run(["config", "show", str(tmp_path / name)]) == 3


def test_config_show_narrow_terminal_keeps_each_setting_on_one_line(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COLUMNS", "40")

    app.run(["config", "show", str(project), "--no-color"])

    lines = capsys.readouterr().out.splitlines()
    assert any(
        line.startswith("limits.max_seconds ") and line.endswith("COVENANCE_LIMITS_MAX_SECONDS")
        for line in lines
    )


def test_config_show_warns_about_misspelled_variable_without_its_value(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("COVENANCE_LIMIT_MAX_STEPS", SECRET)

    code = app.run(["config", "show", str(project), "-o", "json", "--quiet"])

    captured = capsys.readouterr()
    warning = " ".join(captured.err.split())
    assert code == 0
    assert "COVENANCE_LIMIT_MAX_STEPS is not a setting" in warning
    assert "Did you mean COVENANCE_LIMITS_MAX_STEPS?" in warning
    assert SECRET not in captured.out + captured.err
    assert json.loads(captured.out)
