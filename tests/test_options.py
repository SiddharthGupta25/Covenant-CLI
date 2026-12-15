"""Unit tests for vowlatch.cli.options.apply_shared."""

from __future__ import annotations

import sys
from typing import cast

import pytest
import typer

from vowlatch.cli.options import apply_shared
from vowlatch.cli.output import OutputFormat, Settings


class _FakeContext:
    """Minimal stand-in exposing only the `obj` attribute apply_shared uses."""

    def __init__(self, obj: object = None, invoked_subcommand: str | None = None) -> None:
        self.obj = obj
        self.invoked_subcommand = invoked_subcommand


def _ctx(obj: object = None) -> _FakeContext:
    return _FakeContext(obj)


def _apply(
    ctx: _FakeContext,
    output: OutputFormat | None = None,
    quiet: bool = False,
    verbose: bool = False,
    no_color: bool = False,
) -> Settings:
    apply_shared(cast(typer.Context, ctx), output, quiet, verbose, no_color)
    assert isinstance(ctx.obj, Settings)
    return ctx.obj


def test_apply_shared_without_parent_uses_defaults() -> None:
    assert _apply(_ctx()) == Settings()


def test_apply_shared_returns_printer_bound_to_merged_settings() -> None:
    ctx = _ctx()

    printer = apply_shared(cast(typer.Context, ctx), OutputFormat.JSON, True, False, False)

    assert printer.settings is ctx.obj
    assert printer.settings.output is OutputFormat.JSON


def test_apply_shared_ignores_non_settings_parent_object() -> None:
    assert _apply(_ctx({"not": "settings"}), quiet=True) == Settings(quiet=True)


def test_apply_shared_inherits_values_left_unset() -> None:
    parent = Settings(output=OutputFormat.YAML, quiet=True, verbose=True, no_color=True)

    assert _apply(_ctx(parent)) == parent


def test_apply_shared_explicit_output_overrides_parent() -> None:
    parent = Settings(output=OutputFormat.YAML)

    assert _apply(_ctx(parent), output=OutputFormat.JSON).output is OutputFormat.JSON


@pytest.mark.parametrize(
    ("parent", "field"),
    [
        (Settings(quiet=True), "quiet"),
        (Settings(verbose=True), "verbose"),
        (Settings(no_color=True), "no_color"),
    ],
)
def test_apply_shared_boolean_flag_is_sticky_once_set_by_parent(
    parent: Settings, field: str
) -> None:
    assert getattr(_apply(_ctx(parent)), field) is True


@pytest.mark.parametrize(
    ("flags", "field"),
    [
        ((True, False, False), "quiet"),
        ((False, True, False), "verbose"),
        ((False, False, True), "no_color"),
    ],
)
def test_apply_shared_boolean_flag_set_at_this_level_is_applied(
    flags: tuple[bool, bool, bool], field: str
) -> None:
    quiet, verbose, no_color = flags

    result = _apply(_ctx(Settings()), quiet=quiet, verbose=verbose, no_color=no_color)

    assert getattr(result, field) is True


def _tty(monkeypatch: pytest.MonkeyPatch, value: bool) -> None:
    monkeypatch.setattr(sys.stderr, "isatty", lambda: value)


def test_apply_shared_leaf_command_on_tty_shows_banner(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tty(monkeypatch, True)

    _apply(_ctx())

    assert "█" in capsys.readouterr().err


def test_apply_shared_group_level_does_not_show_banner(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tty(monkeypatch, True)

    _apply(_FakeContext(invoked_subcommand="probe"))

    assert capsys.readouterr().err == ""


def test_apply_shared_without_tty_shows_no_banner(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tty(monkeypatch, False)

    _apply(_ctx())

    assert capsys.readouterr().err == ""


def test_apply_shared_banner_never_touches_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tty(monkeypatch, True)

    _apply(_ctx())

    assert capsys.readouterr().out == ""
