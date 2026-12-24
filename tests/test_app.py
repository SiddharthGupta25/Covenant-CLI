"""CLI contract: help, exit codes, stdout/stderr separation, layering."""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from covenance.cli import app as app_module
from covenance.cli.options import NoColorOpt, OutputOpt, QuietOpt, VerboseOpt, apply_shared
from covenance.core.exit_codes import ExitCode, UsageError, VerdictExit

runner = CliRunner()


@pytest.fixture(autouse=True)
def _probe_command() -> Iterator[None]:
    """Register a throwaway `trial probe` command that exercises the output helpers."""
    group = next(g for g in app_module.app.registered_groups if g.name == "trial")
    assert group.typer_instance is not None
    inst = group.typer_instance

    @inst.command("probe")
    def probe(
        ctx: typer.Context,
        output: OutputOpt = None,
        quiet: QuietOpt = False,
        verbose: VerboseOpt = False,
        no_color: NoColorOpt = False,
        fail: bool = False,
        undecided: bool = False,
        unexpected: bool = False,
    ) -> None:
        printer = apply_shared(ctx, output, quiet, verbose, no_color)
        printer.info("progress line")
        printer.debug("debug line")
        if fail:
            raise UsageError("bad charter")
        if undecided:
            raise VerdictExit(ExitCode.UNDECIDED, "too little evidence")
        if unexpected:
            raise RuntimeError("kaboom")
        printer.result({"status": "kept"})

    yield
    inst.registered_commands.pop()


def test_root_help_lists_every_group_and_exits_zero() -> None:
    result = runner.invoke(app_module.app, ["--help"])
    assert result.exit_code == 0
    for name in app_module.GROUPS:
        assert name in result.output


@pytest.mark.parametrize("group", list(app_module.GROUPS))
def test_group_help_shows_shared_options_and_exits_zero(group: str) -> None:
    result = runner.invoke(app_module.app, [group, "--help"])
    assert result.exit_code == 0
    assert "--output" in result.output
    assert "--no-color" in result.output


def test_probe_json_output_given_verbose_keeps_stdout_machine_readable() -> None:
    result = runner.invoke(app_module.app, ["--verbose", "trial", "probe", "--output", "json"])
    assert result.exit_code == 0
    assert json.loads(result.stdout) == {"status": "kept"}
    assert "progress line" in result.stderr
    assert "debug line" in result.stderr
    assert "progress line" not in result.stdout


def test_probe_yaml_output_prints_block_yaml() -> None:
    result = runner.invoke(app_module.app, ["trial", "probe", "-o", "yaml"])
    assert result.stdout.strip() == "status: kept"


def test_probe_quiet_leaves_stderr_empty() -> None:
    result = runner.invoke(app_module.app, ["--quiet", "trial", "probe", "-o", "json"])
    assert result.stderr == ""
    assert json.loads(result.stdout) == {"status": "kept"}


def test_probe_without_verbose_hides_debug_lines() -> None:
    result = runner.invoke(app_module.app, ["trial", "probe", "-o", "json"])
    assert "debug line" not in result.stderr


def test_probe_no_color_env_emits_no_ansi_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    result = runner.invoke(app_module.app, ["trial", "probe"])
    assert "\x1b[" not in result.stdout


def test_run_invalid_output_value_exits_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert app_module.run(["--output", "xml", "trial"]) == ExitCode.USAGE_ERROR
    assert "xml" in capsys.readouterr().err


def test_run_unknown_option_exits_usage_error() -> None:
    assert app_module.run(["--nope"]) == ExitCode.USAGE_ERROR


def test_run_vow_error_prints_message_on_stderr_and_returns_its_code(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert app_module.run(["trial", "probe", "--fail"]) == ExitCode.USAGE_ERROR
    captured = capsys.readouterr()
    assert "bad charter" in captured.err
    assert captured.out == ""


def test_run_help_returns_ok() -> None:
    assert app_module.run(["--help"]) == ExitCode.OK


def test_core_package_never_imports_cli_or_services() -> None:
    core = Path(app_module.__file__).parents[1] / "core"
    forbidden = {"covenance.cli", "covenance.services"}
    for path in core.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not any(node.module.startswith(f) for f in forbidden), path


def test_run_verdict_undecided_is_not_remapped_to_usage_error() -> None:
    assert app_module.run(["trial", "probe", "--undecided"]) == ExitCode.UNDECIDED


def test_run_success_returns_ok() -> None:
    assert app_module.run(["trial", "probe", "--quiet"]) == ExitCode.OK


def test_run_unexpected_exception_propagates_for_a_traceback() -> None:
    with pytest.raises(RuntimeError, match="kaboom"):
        app_module.run(["trial", "probe", "--unexpected"])


def test_run_without_arguments_shows_help_and_does_not_crash() -> None:
    assert app_module.run([]) in {ExitCode.OK, ExitCode.USAGE_ERROR}


def test_version_flag_prints_version_and_exits_zero() -> None:
    result = runner.invoke(app_module.app, ["--version"])

    assert result.exit_code == 0
    assert result.stdout.startswith("vow ")


def test_options_given_at_group_level_apply_to_command() -> None:
    result = runner.invoke(app_module.app, ["trial", "--output", "json", "probe"])

    assert json.loads(result.stdout) == {"status": "kept"}


def test_options_given_at_root_level_apply_to_command() -> None:
    result = runner.invoke(app_module.app, ["--output", "json", "trial", "probe"])

    assert json.loads(result.stdout) == {"status": "kept"}
