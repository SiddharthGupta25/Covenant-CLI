"""Acceptance: every YAML file `vow init` writes validates against its schema (issue #8)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel

from covenant.core.case_schema import Case
from covenant.core.charter_schema import Charter
from covenant.core.gate_schema import Gate
from covenant.core.project_schema import Limits, ProjectConfig, RunConfig
from covenant.core.validation import validate_model
from covenant.core.yaml_loader import load_yaml_file
from covenant.services.init_templates import TEMPLATES
from covenant.services.init_writer import init_project

_MODELS: dict[str, type[BaseModel]] = {
    "vow.yaml": ProjectConfig,
    "charter.yaml": Charter,
    "gate.yaml": Gate,
    "cases/example.yaml": Case,
}


def _validate(root: Path, name: str) -> BaseModel:
    loaded = load_yaml_file(root / name, name)
    return validate_model(loaded, _MODELS[name], {1})


@pytest.fixture
def project(tmp_path: Path) -> Path:
    init_project(tmp_path)
    return tmp_path


def test_init_every_yaml_template_has_a_schema() -> None:
    yaml_templates = {name for name in TEMPLATES if name.endswith(".yaml")}

    assert yaml_templates == set(_MODELS)


@pytest.mark.parametrize("name", sorted(_MODELS))
def test_init_written_file_validates_against_its_schema(project: Path, name: str) -> None:
    model = _validate(project, name)

    assert isinstance(model, _MODELS[name])


def test_init_example_case_tests_promises_that_the_charter_declares(project: Path) -> None:
    charter = _validate(project, "charter.yaml")
    case = _validate(project, "cases/example.yaml")
    assert isinstance(charter, Charter) and isinstance(case, Case)

    declared = {promise.id for promise in charter.promises}

    assert set(case.tests) <= declared


def test_init_vow_yaml_limits_and_run_match_the_schema_defaults(project: Path) -> None:
    config = _validate(project, "vow.yaml")
    assert isinstance(config, ProjectConfig)

    assert config.limits == Limits()
    assert config.run == RunConfig()


def test_init_judge_is_off_in_the_generated_project(project: Path) -> None:
    config = _validate(project, "vow.yaml")
    assert isinstance(config, ProjectConfig)

    assert config.judge.enabled is False
    assert config.judge.api_key is None
