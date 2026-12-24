"""Unit tests for the version check."""

from __future__ import annotations

import pytest

from covenance.core.located_error import ConfigError
from covenance.core.versioning import check_version
from covenance.core.yaml_loader import load_yaml_text


def _fail(text: str, supported: tuple[int, ...] = (1,)) -> ConfigError:
    loaded = load_yaml_text(text, "charter.yaml")
    with pytest.raises(ConfigError) as info:
        check_version(loaded, supported)
    return info.value


def test_check_version_supported_returns_version() -> None:
    loaded = load_yaml_text("version: 2\nname: x\n", "a.yaml")

    assert check_version(loaded, {1, 2}) == 2


def test_check_version_missing_points_at_document_start_with_fix() -> None:
    error = _fail("name: x\n").errors[0]

    assert error.message == "missing `version`"
    assert (error.line, error.column) == (1, 1)
    assert error.fix == "Add `version: 1` at the top of the file."


@pytest.mark.parametrize("raw", ['"1"', "1.0", "true", "null", "[1]"])
def test_check_version_wrong_type_is_rejected(raw: str) -> None:
    error = _fail(f"name: x\nversion: {raw}\n").errors[0]

    assert "whole number" in error.message
    assert (error.line, error.field) == (2, "version")
    assert "without quotes" in error.fix


def test_check_version_newer_than_supported_suggests_upgrade() -> None:
    error = _fail("version: 9\n").errors[0]

    assert error.message == "unsupported version 9 (supported: 1)"
    assert "Upgrade covenance" in error.fix


def test_check_version_older_than_newest_suggests_migrating() -> None:
    error = _fail("version: 1\n", supported=(2, 3)).errors[0]

    assert "supported: 2, 3" in error.message
    assert "`version: 3`" in error.fix


@pytest.mark.parametrize("raw", ["0", "-1"])
def test_check_version_zero_or_negative_is_unsupported(raw: str) -> None:
    assert "unsupported version" in _fail(f"version: {raw}\n").errors[0].message


def test_check_version_exit_code_is_usage_error() -> None:
    assert _fail("name: x\n").exit_code == 3


def test_check_version_empty_supported_raises_value_error() -> None:
    loaded = load_yaml_text("version: 1\n", "a.yaml")

    with pytest.raises(ValueError, match="at least one"):
        check_version(loaded, set())
