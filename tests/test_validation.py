"""Unit tests for mapping Pydantic errors onto located errors."""

from __future__ import annotations

from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict, model_validator

from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_text


class _Promise(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Literal["must", "must never", "should"]


class _Charter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    promises: list[_Promise]


class _Pair(BaseModel):
    version: int
    low: int
    high: int

    @model_validator(mode="after")
    def _ordered(self) -> _Pair:
        if self.low > self.high:
            raise ValueError("low must not exceed high")
        return self


def _errors(text: str, model: type[BaseModel] = _Charter) -> tuple[LocatedError, ...]:
    loaded = load_yaml_text(text, "charter.yaml")
    with pytest.raises(ConfigError) as info:
        validate_model(loaded, model, {1})
    return info.value.errors


def test_validate_model_valid_data_returns_model() -> None:
    loaded = load_yaml_text("version: 1\npromises:\n  - {id: a, kind: must}\n", "c.yaml")

    charter = validate_model(loaded, _Charter, {1})

    assert charter.promises[0].id == "a"


def test_validate_model_bad_nested_field_reports_line_and_dotted_path() -> None:
    text = "version: 1\npromises:\n  - id: a\n    kind: must\n  - id: b\n    kind: maybe\n"

    error = _errors(text)[0]

    assert error.field == "promises[1].kind"
    assert (error.file, error.line) == ("charter.yaml", 6)
    assert "must never" in error.fix


def test_validate_model_missing_key_points_at_parent_with_fix() -> None:
    error = _errors("version: 1\npromises:\n  - id: a\n")[0]

    assert error.field == "promises[0].kind"
    assert error.line == 3
    assert error.fix == "Add the required `kind` key."


def test_validate_model_unknown_key_points_at_the_key() -> None:
    error = _errors("version: 1\npromises: []\nextra: 1\n")[0]

    assert (error.field, error.line, error.column) == ("extra", 3, 1)
    assert "spelling" in error.fix


def test_validate_model_wrong_type_has_generic_fix() -> None:
    error = _errors("version: 1\npromises: nope\n")[0]

    assert error.field == "promises"
    assert error.line == 2
    assert error.fix


def test_validate_model_reports_every_problem_in_one_error() -> None:
    errors = _errors("version: 1\npromises:\n  - {id: 3, kind: x}\nbad: 1\n")

    assert {e.field for e in errors} == {"promises[0].id", "promises[0].kind", "bad"}


def test_validate_model_model_level_error_has_empty_field() -> None:
    error = _errors("version: 1\nlow: 5\nhigh: 1\n", _Pair)[0]

    assert error.field == ""
    assert "low must not exceed high" in error.message


def test_validate_model_checks_version_before_fields() -> None:
    error = _errors("version: 7\npromises: nope\n")[0]

    assert error.message.startswith("unsupported version 7")


def test_validate_model_error_exit_code_is_usage_error() -> None:
    loaded = load_yaml_text("version: 1\n", "c.yaml")
    with pytest.raises(ConfigError) as info:
        validate_model(loaded, _Charter, {1})

    assert info.value.exit_code == 3


def test_validate_model_value_error_message_drops_pydantic_prefix() -> None:
    error = _errors("version: 1\nlow: 5\nhigh: 1\n", _Pair)[0]

    assert error.message == "low must not exceed high"


def test_validate_model_non_value_error_message_is_left_alone() -> None:
    error = _errors("version: 1\nlow: x\nhigh: 1\n", _Pair)[0]

    assert error.message.startswith("Input should be a valid integer")
