"""Tests for the dataset checks shared by `vow draft lint` and `vow trial run`."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.core.located_error import ConfigError
from covenance.core.yaml_loader import LoadedYaml, load_yaml_file
from covenance.services.datasets import load_rows, missing_value_errors, reference_error


def _case(root: Path) -> LoadedYaml:
    path = root / "c.yaml"
    path.write_text("for_each: d.yaml\ninput: '{a} {b}'\n", encoding="utf-8")
    return load_yaml_file(path, "cases/c.yaml")


def test_reference_error_existing_file_is_none(tmp_path: Path) -> None:
    (tmp_path / "d.yaml").write_text("", encoding="utf-8")

    assert reference_error(_case(tmp_path), "d.yaml", tmp_path) is None


@pytest.mark.parametrize(
    ("reference", "match"),
    [("nope.yaml", "not found"), ("../d.yaml", "outside the project")],
)
def test_reference_error_unusable_path_points_at_for_each(
    tmp_path: Path, reference: str, match: str
) -> None:
    error = reference_error(_case(tmp_path), reference, tmp_path)

    assert error is not None
    assert (error.file, error.line, error.field) == ("cases/c.yaml", 1, "for_each")
    assert match in error.message


def test_load_rows_invalid_dataset_names_the_dataset_file(tmp_path: Path) -> None:
    (tmp_path / "d.yaml").write_text("version: 1\nrow: []\n", encoding="utf-8")

    with pytest.raises(ConfigError) as caught:
        load_rows(_case(tmp_path), "d.yaml", tmp_path)

    assert {error.file for error in caught.value.errors} == {"d.yaml"}


def test_missing_value_errors_names_each_incomplete_row_once(tmp_path: Path) -> None:
    errors = missing_value_errors(
        _case(tmp_path), "d.yaml", "{b} {a} {b}", [{"a": 1, "b": 2}, {}, {"a": 1}]
    )

    assert [error.message for error in errors] == [
        "row 2 of `d.yaml` has no value for `a`, `b`",
        "row 3 of `d.yaml` has no value for `b`",
    ]
