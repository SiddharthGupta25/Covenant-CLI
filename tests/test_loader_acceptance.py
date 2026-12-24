"""Acceptance tests for issue #7: files on disk through loader and validation."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict

from covenance.core.exit_codes import ExitCode
from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_file

NAME = "charter.yaml"


class _Promise(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Literal["must", "must never", "should"]


class _Charter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    promises: list[_Promise]


def _load_and_validate(tmp_path: Path, text: str) -> _Charter:
    path = tmp_path / NAME
    path.write_text(text, encoding="utf-8")
    return validate_model(load_yaml_file(path, NAME), _Charter, {1})


def _first_error(tmp_path: Path, text: str) -> LocatedError:
    with pytest.raises(ConfigError) as info:
        _load_and_validate(tmp_path, text)
    assert info.value.exit_code is ExitCode.USAGE_ERROR
    return info.value.errors[0]


def test_acceptance_valid_charter_loads(tmp_path: Path) -> None:
    charter = _load_and_validate(tmp_path, "version: 1\npromises:\n  - {id: a, kind: must}\n")

    assert charter.promises[0].kind == "must"


@pytest.mark.parametrize(
    "tag",
    ["!!python/object:os.system", "!!python/object/apply:os.system", "!!python/name:os.system"],
)
def test_acceptance_python_tag_is_rejected_with_file_and_line(tmp_path: Path, tag: str) -> None:
    text = f"version: 1\npromises:\n  - id: a\n    kind: {tag} must\n"

    error = _first_error(tmp_path, text)

    assert (error.file, error.line) == (NAME, 4)
    assert "not allowed" in error.message


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("promises: []\n", "missing `version`"),
        ("version: 3\npromises: []\n", "unsupported version 3"),
        ("version: '1'\npromises: []\n", "must be a whole number"),
    ],
)
def test_acceptance_bad_version_is_reported_with_fix(
    tmp_path: Path, text: str, message: str
) -> None:
    error = _first_error(tmp_path, text)

    assert message in error.message
    assert error.fix
    assert error.file == NAME


def test_acceptance_bad_field_reports_file_line_and_dotted_path(tmp_path: Path) -> None:
    text = "version: 1\npromises:\n  - {id: a, kind: must}\n  - id: b\n    kind: maybe\n"

    error = _first_error(tmp_path, text)

    assert (error.file, error.line, error.field) == (NAME, 5, "promises[1].kind")
    assert error.render().startswith(f"{NAME}:5:")


def test_acceptance_malformed_yaml_reports_file_and_line(tmp_path: Path) -> None:
    error = _first_error(tmp_path, "version: 1\npromises: [\n  - id: a\n")

    assert error.file == NAME
    assert error.line is not None
    assert error.message.startswith("invalid YAML")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "file is empty"),
        ("- a\n", "top level must be a mapping"),
        ("version: 1\nversion: 1\n", "duplicate key `version`"),
    ],
)
def test_acceptance_structural_problems_end_in_exit_code_3(
    tmp_path: Path, text: str, message: str
) -> None:
    assert message in _first_error(tmp_path, text).message


def test_acceptance_loading_never_runs_project_code(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    text = (
        "version: 1\npromises: []\n"
        f"x: !!python/object/apply:pathlib.Path.touch [{marker.as_posix()!r}]\n"
    )

    with pytest.raises(ConfigError):
        _load_and_validate(tmp_path, text)

    assert not marker.exists()
