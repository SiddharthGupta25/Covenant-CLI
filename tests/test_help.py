"""Unit tests for covenance.cli.help."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from covenance.cli.app import GROUPS, app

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


def test_command_help_lists_arguments_apart_from_options() -> None:
    out = runner.invoke(app, ["explain", "--help"]).stdout

    assert "vow explain <promise-id> [path] [options]" in out
    arguments, options = out.split("Arguments")[1].split("Options")
    assert "<promise-id>" in arguments and "[path]" in arguments
    assert "Id of the promise in charter.yaml." in arguments
    assert "promise" not in options.split("--run")[0]
    assert "<path>" not in out


@pytest.mark.parametrize("command", [["init"], ["doctor"], ["draft", "lint"], ["trial", "run"]])
def test_command_help_shows_the_optional_path_argument(command: list[str]) -> None:
    out = runner.invoke(app, [*command, "--help"]).stdout

    assert f"vow {' '.join(command)} [path] [options]" in out


def test_pin_save_help_shows_name_then_path() -> None:
    out = runner.invoke(app, ["pin", "save", "--help"]).stdout

    assert "vow pin save <name> [path] [options]" in out


def test_help_without_arguments_has_no_arguments_section() -> None:
    assert "Arguments" not in runner.invoke(app, ["--help"]).stdout


def test_trial_diff_help_shows_against_and_path() -> None:
    out = runner.invoke(app, ["trial", "diff", "--help"]).stdout

    assert "vow trial diff [path] [options]" in out
    assert "--against" in out
