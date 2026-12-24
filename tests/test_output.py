"""Unit tests for covenance.cli.output."""

from __future__ import annotations

import json

import pytest

from covenance.cli.output import OutputFormat, Printer, Settings


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)


def test_settings_defaults_are_table_and_not_quiet() -> None:
    settings = Settings()

    assert settings.output is OutputFormat.TABLE
    assert not (settings.quiet or settings.verbose or settings.no_color)


@pytest.mark.parametrize(
    ("flag", "env", "expected"),
    [
        (False, None, False),
        (True, None, True),
        (False, "1", True),
        (False, "", False),
        (True, "1", True),
    ],
)
def test_color_disabled_combines_flag_and_no_color_env(
    monkeypatch: pytest.MonkeyPatch, flag: bool, env: str | None, expected: bool
) -> None:
    if env is not None:
        monkeypatch.setenv("NO_COLOR", env)

    assert Settings(no_color=flag).color_disabled is expected


def test_result_json_writes_valid_json_to_stdout_only(
    capsys: pytest.CaptureFixture[str],
) -> None:
    printer = Printer(Settings(output=OutputFormat.JSON))

    printer.result({"status": "kept", "count": 2})

    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"status": "kept", "count": 2}
    assert captured.err == ""


def test_result_json_is_not_wrapped_for_long_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    long_value = "x" * 500
    printer = Printer(Settings(output=OutputFormat.JSON))

    printer.result({"v": long_value})

    assert json.loads(capsys.readouterr().out) == {"v": long_value}


def test_result_json_serialises_non_json_values_as_strings(
    capsys: pytest.CaptureFixture[str],
) -> None:
    printer = Printer(Settings(output=OutputFormat.JSON))

    printer.result({"fmt": OutputFormat.YAML, "n": None})

    assert json.loads(capsys.readouterr().out) == {"fmt": "yaml", "n": None}


def test_result_yaml_uses_block_style(capsys: pytest.CaptureFixture[str]) -> None:
    printer = Printer(Settings(output=OutputFormat.YAML))

    printer.result({"status": "kept", "items": ["a", "b"]})

    assert capsys.readouterr().out == "status: kept\nitems:\n- a\n- b\n"


def test_result_table_lists_keys_and_values(capsys: pytest.CaptureFixture[str]) -> None:
    printer = Printer(Settings(output=OutputFormat.TABLE))

    printer.result({"status": "kept"})

    out = capsys.readouterr().out
    assert "status" in out
    assert "kept" in out


def test_result_table_empty_data_prints_no_rows(
    capsys: pytest.CaptureFixture[str],
) -> None:
    Printer(Settings()).result({})

    assert capsys.readouterr().out.strip() == ""


def test_result_table_does_not_interpret_markup_in_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    Printer(Settings()).result({"k": "[bold]x[/bold]"})

    assert "[bold]x[/bold]" in capsys.readouterr().out


def test_info_writes_to_stderr_not_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    Printer(Settings()).info("working")

    captured = capsys.readouterr()
    assert "working" in captured.err
    assert captured.out == ""


def test_info_is_suppressed_when_quiet(capsys: pytest.CaptureFixture[str]) -> None:
    Printer(Settings(quiet=True)).info("working")

    assert capsys.readouterr().err == ""


def test_info_does_not_interpret_markup(capsys: pytest.CaptureFixture[str]) -> None:
    Printer(Settings()).info("[red]literal[/red]")

    assert "[red]literal[/red]" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("verbose", "quiet", "shown"),
    [(False, False, False), (True, False, True), (True, True, False), (False, True, False)],
)
def test_debug_shown_only_when_verbose_and_not_quiet(
    capsys: pytest.CaptureFixture[str], verbose: bool, quiet: bool, shown: bool
) -> None:
    Printer(Settings(verbose=verbose, quiet=quiet)).debug("detail")

    captured = capsys.readouterr()
    assert ("detail" in captured.err) is shown
    assert captured.out == ""


def test_error_is_prefixed_and_shown_even_when_quiet(
    capsys: pytest.CaptureFixture[str],
) -> None:
    Printer(Settings(quiet=True)).error("bad charter")

    captured = capsys.readouterr()
    assert captured.err.strip() == "✘ error bad charter"
    assert captured.out == ""


def test_info_is_prefixed_with_chevron(capsys: pytest.CaptureFixture[str]) -> None:
    Printer(Settings()).info("working")

    assert capsys.readouterr().err.strip() == "› working"


def test_verdict_prints_badge_and_label_on_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    Printer(Settings()).verdict("PR-01 never_broken", "kept")

    captured = capsys.readouterr()
    assert captured.out.strip() == "✔ kept       PR-01 never_broken"
    assert captured.err == ""


def test_verdict_uses_plain_badge_when_color_disabled(
    capsys: pytest.CaptureFixture[str],
) -> None:
    Printer(Settings(no_color=True)).verdict("PR-02", "broken")

    assert capsys.readouterr().out.strip() == "[BROKEN]     PR-02"


def test_verdict_unknown_value_raises_value_error() -> None:
    with pytest.raises(ValueError, match="unknown verdict: 'maybe'"):
        Printer(Settings()).verdict("PR-03", "maybe")


def test_verdict_labels_align_across_verdicts(capsys: pytest.CaptureFixture[str]) -> None:
    printer = Printer(Settings(no_color=True))

    printer.verdict("A", "kept")
    printer.verdict("B", "undecided")

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].index("A") == lines[1].index("B")


def test_banner_writes_wordmark_tagline_and_version_to_stderr(
    capsys: pytest.CaptureFixture[str], fake_terminal: None
) -> None:
    Printer(Settings()).banner()

    captured = capsys.readouterr()
    assert "█" in captured.err
    assert "promises, kept." in captured.err
    assert "v0." in captured.err
    assert captured.out == ""


@pytest.mark.parametrize(
    "settings",
    [
        Settings(quiet=True),
        Settings(output=OutputFormat.JSON),
        Settings(output=OutputFormat.YAML),
    ],
)
def test_banner_is_suppressed_for_quiet_and_machine_formats(
    capsys: pytest.CaptureFixture[str], fake_terminal: None, settings: Settings
) -> None:
    Printer(settings).banner()

    assert capsys.readouterr().err == ""


def test_banner_on_terminal_animates_and_ends_on_static_banner(
    capsys: pytest.CaptureFixture[str], fake_terminal: None
) -> None:
    delays: list[float] = []

    Printer(Settings(), sleep=delays.append).banner(animate=True)

    captured = capsys.readouterr()
    assert len(delays) > 1
    assert "promises, kept." in captured.err
    assert captured.out == ""


def test_banner_with_no_color_on_terminal_skips_animation(
    capsys: pytest.CaptureFixture[str], fake_terminal: None
) -> None:
    delays: list[float] = []

    Printer(Settings(no_color=True), sleep=delays.append).banner(animate=True)

    assert delays == []
    assert "promises, kept." in capsys.readouterr().err


def test_banner_on_terminal_is_static_unless_animation_requested(
    capsys: pytest.CaptureFixture[str], fake_terminal: None
) -> None:
    delays: list[float] = []

    Printer(Settings(), sleep=delays.append).banner()

    assert delays == []
    assert "promises, kept." in capsys.readouterr().err


_ROWS = [
    {"name": "a", "status": "pass", "detail": "fine", "fix": ""},
    {"name": "b", "status": "fail", "detail": "broke", "fix": "do x"},
]
_STYLES = {"pass": "green", "fail": "red"}


def test_records_animate_on_terminal_resolve_to_glyphs(
    capsys: pytest.CaptureFixture[str], fake_terminal: None
) -> None:
    delays: list[float] = []

    Printer(Settings(), sleep=delays.append).records(_ROWS, _STYLES, animate=True)

    out = capsys.readouterr().out
    assert len(delays) == 6
    assert "✔ pass" in out
    assert "✘ fail" in out
    assert "fix: do x" in out


def test_records_on_terminal_without_animate_prints_glyphs_without_delay(
    capsys: pytest.CaptureFixture[str], fake_terminal: None
) -> None:
    delays: list[float] = []

    Printer(Settings(), sleep=delays.append).records(_ROWS, _STYLES)

    assert delays == []
    assert "✔ pass" in capsys.readouterr().out


@pytest.mark.parametrize("settings", [Settings(no_color=True), Settings(quiet=True)])
def test_records_animation_is_skipped_for_no_color_and_quiet(
    capsys: pytest.CaptureFixture[str], fake_terminal: None, settings: Settings
) -> None:
    delays: list[float] = []

    Printer(settings, sleep=delays.append).records(_ROWS, _STYLES, animate=True)

    out = capsys.readouterr().out
    assert delays == []
    assert "fine" in out
    if settings.no_color:
        assert "✔" not in out


def test_records_when_piped_are_plain_words_without_glyphs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    Printer(Settings()).records(_ROWS, _STYLES, animate=True)

    out = capsys.readouterr().out
    assert "pass" in out
    assert "✔" not in out


def test_banner_is_suppressed_when_stderr_is_not_a_terminal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    Printer(Settings()).banner(animate=True)

    assert capsys.readouterr().err == ""
