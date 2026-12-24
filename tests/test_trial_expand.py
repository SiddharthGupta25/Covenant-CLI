"""Tests for expanding cases into runs, including `for_each` datasets (#28)."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.core.located_error import ConfigError
from covenance.services.trial_expand import expand_case
from covenance.services.trial_select import ProjectCase, load_cases


def _project(root: Path, case: str, dataset: str | None = None) -> ProjectCase:
    (root / "cases").mkdir()
    (root / "cases" / "c.yaml").write_text(case, encoding="utf-8")
    if dataset is not None:
        (root / "data").mkdir()
        (root / "data" / "d.yaml").write_text(dataset, encoding="utf-8")
    return load_cases(root)[0]


_HEAD = "version: 1\nid: c\ntests: [p]\n"


def test_expand_case_single_input_is_one_run(tmp_path: Path) -> None:
    case = _project(tmp_path, _HEAD + "input: 'Hi {there}'\n")

    runs = expand_case(case, tmp_path)

    assert [(r.run_id, r.messages) for r in runs] == [("c", ("Hi {there}",))]


def test_expand_case_turns_keep_order(tmp_path: Path) -> None:
    case = _project(tmp_path, _HEAD + "turns:\n  - user: one\n  - user: two\n")

    assert expand_case(case, tmp_path)[0].messages == ("one", "two")


def test_expand_case_for_each_makes_one_run_per_row(tmp_path: Path) -> None:
    case = _project(
        tmp_path,
        _HEAD + "for_each: data/d.yaml\ninput: 'Fly to {city} x{n} {ok} {1, 2}'\n",
        "version: 1\nrows:\n"
        "  - {city: Pune, n: 2, ok: true}\n"
        "  - {city: Delhi, n: 1.5, ok: false}\n",
    )

    runs = expand_case(case, tmp_path)

    assert [(r.run_id, r.messages) for r in runs] == [
        ("c--1", ("Fly to Pune x2 true {1, 2}",)),
        ("c--2", ("Fly to Delhi x1.5 false {1, 2}",)),
    ]


def test_expand_case_missing_placeholder_value_is_located_error(tmp_path: Path) -> None:
    case = _project(
        tmp_path,
        _HEAD + "for_each: data/d.yaml\ninput: 'Fly to {city}'\n",
        "version: 1\nrows:\n  - {city: Pune}\n  - {town: Delhi}\n",
    )

    with pytest.raises(ConfigError, match=r"row 2.*`city`"):
        expand_case(case, tmp_path)


@pytest.mark.parametrize(
    ("dataset", "match"),
    [
        (None, "not found"),
        ("version: 1\nrows: []\n", "rows"),
        ("version: 1\nrows: [{a: [1]}]\n", "rows"),
        ("version: 2\nrows: [{a: 1}]\n", "version"),
    ],
)
def test_expand_case_bad_dataset_is_config_error(
    tmp_path: Path, dataset: str | None, match: str
) -> None:
    case = _project(tmp_path, _HEAD + "for_each: data/d.yaml\ninput: 'x {a}'\n", dataset)

    with pytest.raises(ConfigError, match=match):
        expand_case(case, tmp_path)


def test_expand_case_dataset_outside_project_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (tmp_path / "d.yaml").write_text("version: 1\nrows: [{a: 1}]\n", encoding="utf-8")
    case = _project(root, _HEAD + "for_each: ../d.yaml\ninput: 'x {a}'\n")

    with pytest.raises(ConfigError, match="outside the project"):
        expand_case(case, root)


@pytest.mark.parametrize("name", ["d.csv", "d.CSV"])
def test_expand_case_csv_dataset_makes_one_run_per_row(tmp_path: Path, name: str) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / name).write_text("origin,city\nPune,Delhi\nPune,007\n", encoding="utf-8")
    case = _project(
        tmp_path, _HEAD + f"for_each: data/{name}\ninput: 'From {{origin}} to {{city}}'\n"
    )

    runs = expand_case(case, tmp_path)

    assert [(r.run_id, r.messages) for r in runs] == [
        ("c--1", ("From Pune to Delhi",)),
        ("c--2", ("From Pune to 007",)),
    ]
