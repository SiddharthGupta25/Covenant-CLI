"""Unit tests for covenant.cli.help."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from covenant.cli.app import GROUPS, app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")


def test_root_help_shows_wordmark_and_version() -> None:
    out = runner.invoke(app, ["--help"]).stdout

    assert "█" in out
    assert "v0." in out


def test_root_help_lists_commands_in_workflow_order() -> None:
    out = runner.invoke(app, ["--help"]).stdout

    positions = [out.index(f"  {name} ") for name in GROUPS]
    assert positions == sorted(positions)


def test_root_help_shows_usage_line() -> None:
    assert "vow <command> [options]" in runner.invoke(app, ["--help"]).stdout


@pytest.mark.parametrize("group", list(GROUPS))
def test_group_help_omits_wordmark_and_shows_group_description(group: str) -> None:
    out = runner.invoke(app, [group, "--help"]).stdout

    assert "█" not in out
    assert GROUPS[group] in out
    assert f"vow {group} <command> [options]" in out


def test_help_output_choice_metavar_has_single_brackets() -> None:
    out = runner.invoke(app, ["--help"]).stdout

    assert "<table|json|yaml>" in out
    assert "<<" not in out


def test_help_flags_have_no_metavar() -> None:
    out = runner.invoke(app, ["--help"]).stdout

    flag_line = next(line for line in out.splitlines() if "--quiet" in line)
    assert "<" not in flag_line


def test_help_lists_every_shared_option() -> None:
    out = runner.invoke(app, ["trial", "--help"]).stdout

    for option in ("--output", "-o", "--quiet", "--verbose", "--no-color"):
        assert option in out


def test_help_goes_to_stdout_not_stderr() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.stderr == ""
    assert result.stdout != ""


def test_doctor_help_tells_users_trace_out_writes_a_jsonl_file() -> None:
    out = " ".join(runner.invoke(app, ["doctor", "--help"]).stdout.split())

    assert "--trace-out" in out
    assert "JSON Lines (.jsonl)" in out
    assert "saves the trace as JSONL" in out


def test_root_help_doctor_line_mentions_jsonl() -> None:
    out = " ".join(runner.invoke(app, ["--help"]).stdout.split())

    assert "saves the trace as JSONL" in out


_CLEAR_SCREEN = "\x1b[2J"


def test_root_help_on_terminal_clears_screen_first(fake_terminal: None) -> None:
    out = runner.invoke(app, ["--help"]).stdout

    assert out.startswith(_CLEAR_SCREEN)


def test_root_help_when_piped_does_not_clear_screen() -> None:
    assert _CLEAR_SCREEN not in runner.invoke(app, ["--help"]).stdout


@pytest.mark.parametrize("group", list(GROUPS))
def test_group_help_on_terminal_does_not_clear_screen(group: str, fake_terminal: None) -> None:
    assert _CLEAR_SCREEN not in runner.invoke(app, [group, "--help"]).stdout
