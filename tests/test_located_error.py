"""Unit tests for LocatedError and ConfigError."""

from __future__ import annotations

import pytest

from covenance.core.exit_codes import ExitCode, UsageError
from covenance.core.located_error import ConfigError, LocatedError


@pytest.mark.parametrize(
    ("line", "column", "expected"),
    [
        (None, None, "charter.yaml"),
        (4, None, "charter.yaml:4"),
        (4, 7, "charter.yaml:4:7"),
        (None, 7, "charter.yaml"),
    ],
)
def test_location_with_partial_position_renders_best_available(
    line: int | None, column: int | None, expected: str
) -> None:
    error = LocatedError(file="charter.yaml", message="bad", line=line, column=column)

    assert error.location() == expected


def test_render_with_field_and_fix_includes_both() -> None:
    error = LocatedError(
        file="charter.yaml",
        message="unknown kind 'maybe'",
        line=12,
        column=5,
        field="promises[1].kind",
        fix="use one of: must, must never, should",
    )

    assert error.render() == (
        "charter.yaml:12:5 [promises[1].kind]: unknown kind 'maybe'\n"
        "  fix: use one of: must, must never, should"
    )


def test_render_without_field_or_fix_is_single_line() -> None:
    assert LocatedError(file="a.yaml", message="empty file").render() == "a.yaml: empty file"


def test_config_error_maps_to_usage_exit_code() -> None:
    error = ConfigError([LocatedError(file="a.yaml", message="bad")])

    assert isinstance(error, UsageError)
    assert error.exit_code is ExitCode.USAGE_ERROR


def test_config_error_joins_all_problems_in_message() -> None:
    first = LocatedError(file="a.yaml", message="one", line=1)
    second = LocatedError(file="b.yaml", message="two", line=2)

    error = ConfigError([first, second])

    assert error.errors == (first, second)
    assert str(error) == "a.yaml:1: one\nb.yaml:2: two"


def test_config_error_without_problems_raises_value_error() -> None:
    with pytest.raises(ValueError, match="at least one"):
        ConfigError([])
