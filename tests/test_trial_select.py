"""Tests for case discovery and selection (#28, VL-20)."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.core.exit_codes import UsageError
from covenance.core.located_error import ConfigError
from covenance.services.trial_select import CaseSelector, load_cases, select_cases


def _write_case(root: Path, name: str, *, tags: str = "[]", tests: str = "[p1]") -> None:
    path = root / "cases" / f"{name}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"version: 1\nid: {name}\ntags: {tags}\ntests: {tests}\ninput: hi\n", encoding="utf-8"
    )


@pytest.fixture
def project(tmp_path: Path) -> Path:
    _write_case(tmp_path, "alpha", tags="[smoke]", tests="[p1]")
    _write_case(tmp_path, "beta", tags="[smoke, slow]", tests="[p2]")
    _write_case(tmp_path, "gamma", tags="[slow]", tests="[p1, p2]")
    return tmp_path


def _ids(root: Path, selector: CaseSelector) -> list[str]:
    return [c.model.id for c in select_cases(load_cases(root), selector)]


def test_load_cases_orders_by_file_name_and_uses_posix_paths(project: Path) -> None:
    cases = load_cases(project)

    assert [c.file for c in cases] == ["cases/alpha.yaml", "cases/beta.yaml", "cases/gamma.yaml"]


def test_load_cases_without_cases_dir_returns_empty(tmp_path: Path) -> None:
    assert load_cases(tmp_path) == []


def test_load_cases_invalid_case_raises_config_error(project: Path) -> None:
    (project / "cases" / "bad.yaml").write_text("version: 1\nid: bad\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        load_cases(project)


def test_select_empty_selector_keeps_every_case(project: Path) -> None:
    assert _ids(project, CaseSelector()) == ["alpha", "beta", "gamma"]


@pytest.mark.parametrize(
    ("selector", "expected"),
    [
        (CaseSelector(cases=("beta",)), ["beta"]),
        (CaseSelector(cases=("alpha", "gamma")), ["alpha", "gamma"]),
        (CaseSelector(tags=("slow",)), ["beta", "gamma"]),
        (CaseSelector(tags=("smoke", "slow")), ["alpha", "beta", "gamma"]),
        (CaseSelector(promises=("p2",)), ["beta", "gamma"]),
        (CaseSelector(files=("cases/a*.yaml",)), ["alpha"]),
        (CaseSelector(files=("*gamma.yaml",)), ["gamma"]),
        (CaseSelector(tags=("slow",), promises=("p1",)), ["gamma"]),
        (CaseSelector(cases=("alpha",), tags=("slow",), promises=("p1",)), []),
    ],
)
def test_select_cases_filters_and_combines(
    project: Path, selector: CaseSelector, expected: list[str]
) -> None:
    cases = load_cases(project)

    if not expected:
        with pytest.raises(UsageError):
            select_cases(cases, selector)
    else:
        assert [c.model.id for c in select_cases(cases, selector)] == expected


def test_select_cases_no_match_names_the_options(project: Path) -> None:
    with pytest.raises(UsageError, match=r"--case beta --tag nope.*3 cases"):
        select_cases(load_cases(project), CaseSelector(cases=("beta",), tags=("nope",)))


def test_select_cases_empty_project_is_usage_error(tmp_path: Path) -> None:
    with pytest.raises(UsageError, match="No cases found"):
        select_cases([], CaseSelector())
