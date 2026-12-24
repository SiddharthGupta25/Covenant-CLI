"""`/doctor` and `/lint` report the same items and statuses as the CLI commands."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from covenance.cli.app import app
from covenance.cli.output import printable
from covenance.cli.tui import commands, results
from covenance.cli.tui.results import Item, Report, build_report, render
from covenance.core.exit_codes import EnvironmentFailure
from covenance.services.init_writer import init_project


def _empty(root: Path) -> None:
    del root


def _initialised(root: Path) -> None:
    init_project(root)


def _broken_yaml(root: Path) -> None:
    init_project(root)
    (root / "vow.yaml").write_text("version: [\n", encoding="utf-8")


_PROJECTS = [_empty, _initialised, _broken_yaml]


def _cli_json(*args: str) -> list[dict[str, str | int | None]]:
    outcome = CliRunner().invoke(app, [*args, "--output", "json", "--quiet"])
    rows: list[dict[str, str | int | None]] = json.loads(outcome.stdout)
    return rows


@pytest.mark.parametrize("make", _PROJECTS)
def test_doctor_report_matches_the_cli(tmp_path: Path, make: Callable[[Path], None]) -> None:
    make(tmp_path)

    report = build_report(commands.DOCTOR, tmp_path)

    expected = _cli_json("doctor", str(tmp_path))
    assert [(i.label, i.status, i.detail, i.fix) for i in report.items] == [
        (row["name"], row["status"], row["detail"], row["fix"]) for row in expected
    ]


@pytest.mark.parametrize("make", _PROJECTS)
def test_lint_report_matches_the_cli(tmp_path: Path, make: Callable[[Path], None]) -> None:
    make(tmp_path)

    report = build_report(commands.LINT, tmp_path)

    expected = _cli_json("draft", "lint", str(tmp_path))
    errors = [item for item in report.items if item.status == "fail"]
    assert [(i.detail, i.fix) for i in errors] == [(row["message"], row["fix"]) for row in expected]
    for item, row in zip(errors, expected, strict=True):
        assert item.label.startswith(str(row["file"]))
    assert report.failed is bool(expected)


@pytest.mark.parametrize(
    ("make", "summary", "failed"),
    [
        (_empty, "vow.yaml not found", True),
        (_initialised, "all checks passed", False),
        (_broken_yaml, "vow.yaml is not valid YAML", True),
    ],
)
def test_doctor_summary_says_what_went_wrong(
    tmp_path: Path, make: Callable[[Path], None], summary: str, failed: bool
) -> None:
    make(tmp_path)

    report = build_report(commands.DOCTOR, tmp_path)

    assert (report.summary, report.failed) == (summary, failed)


@pytest.mark.parametrize(
    ("error", "summary"),
    [
        (EnvironmentFailure("disk is gone"), "disk is gone"),
        (RuntimeError("boom"), "unexpected error: RuntimeError: boom"),
    ],
)
def test_an_error_becomes_the_report(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, error: Exception, summary: str
) -> None:
    def fail(root: Path) -> None:
        raise error

    monkeypatch.setattr(results, "lint_project", fail)

    report = build_report(commands.LINT, tmp_path)

    assert report == Report("/lint", (), summary, True)


def test_build_report_refuses_a_command_without_one(tmp_path: Path) -> None:
    assert not results.has_report(commands.TRIAL_RUN)
    with pytest.raises(KeyError):
        build_report(commands.TRIAL_RUN, tmp_path)


@pytest.mark.parametrize("hostile", ["[red]x[/]", "a\x1b[2Jb", "bell\x07", "right\u202eleft"])
def test_render_shows_file_text_literally(hostile: str) -> None:
    report = Report("/lint", (Item(hostile, "fail", hostile, hostile),), hostile, True)

    text = render(report).plain

    assert text.count(printable(hostile)) == 4
    assert all(character == "\n" or character.isprintable() for character in text)
