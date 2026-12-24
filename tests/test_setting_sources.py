"""Where each resolved setting came from (VL-10)."""

from __future__ import annotations

from typing import Any

import pytest

from covenance.core.located_error import ConfigError
from covenance.core.project_schema import ProjectConfig
from covenance.services.settings import (
    SettingValue,
    closest_variable,
    resolved_values,
    unknown_variables,
)


def _config(**extra: Any) -> ProjectConfig:
    agent = {"adapter": "python", "target": "app:run"}
    return ProjectConfig.model_validate({"version": 1, "agent": agent, **extra})


def _by_key(values: list[SettingValue]) -> dict[str, tuple[Any, str]]:
    return {value.key: (value.value, value.source) for value in values}


def test_resolved_values_minimal_config_tells_file_from_default() -> None:
    values = _by_key(resolved_values(_config(), {}))

    assert values["agent.target"] == ("app:run", "vow.yaml")
    assert values["limits.max_steps"] == (20, "default")
    assert values["judge.api_key"] == (None, "default")
    assert values["tools"] == ({}, "default")


def test_resolved_values_written_default_is_from_file() -> None:
    values = _by_key(resolved_values(_config(limits={"max_steps": 20}, tools={}), {}))

    assert values["limits.max_steps"] == (20, "vow.yaml")
    assert values["limits.max_seconds"] == (60.0, "default")
    assert values["tools"] == ({}, "vow.yaml")


@pytest.mark.parametrize("limits", [{}, {"max_seconds": 10}])
def test_resolved_values_environment_beats_default_and_file(limits: dict[str, int]) -> None:
    env = {"COVENANCE_LIMITS_MAX_SECONDS": "30"}

    values = _by_key(resolved_values(_config(limits=limits), env))

    assert values["limits.max_seconds"] == (30.0, "env COVENANCE_LIMITS_MAX_SECONDS")


@pytest.mark.parametrize("blank", ["", "   "])
def test_resolved_values_blank_variable_is_ignored(blank: str) -> None:
    env = {"COVENANCE_LIMITS_MAX_STEPS": blank}

    values = _by_key(resolved_values(_config(limits={"max_steps": 5}), env))

    assert values["limits.max_steps"] == (5, "vow.yaml")


def test_resolved_values_mappings_give_one_row_per_entry_in_schema_order() -> None:
    config = _config(
        tools={"orders.refund": {"changes_state": True}},
        checks={"local.mine": "checks:mine"},
    )

    keys = [value.key for value in resolved_values(config, {})]

    assert keys[:4] == ["version", "agent.adapter", "agent.target", "agent.headers"]
    assert keys[4] == "tools.orders.refund.changes_state"
    assert "checks.local.mine" in keys
    assert keys.index("limits.max_steps") < keys.index("run.repeat") < keys.index("versions.agent")


def test_resolved_values_lists_every_setting_once() -> None:
    keys = [value.key for value in resolved_values(_config(), {})]

    assert len(keys) == len(set(keys))
    assert {"privacy.redact.fields", "plugins", "explain.context_steps"} <= set(keys)


def test_resolved_values_bad_variable_raises_config_error() -> None:
    with pytest.raises(ConfigError, match="COVENANCE_LIMITS_MAX_STEPS"):
        resolved_values(_config(), {"COVENANCE_LIMITS_MAX_STEPS": "many"})


def test_unknown_variables_lists_only_set_covenance_names_that_are_not_settings() -> None:
    env = {
        "COVENANCE_LIMIT_MAX_STEPS": "5",
        "COVENANCE_LIMITS_MAX_STEPS": "5",
        "COVENANCE_BLANK": " ",
        "PATH": "x",
    }

    assert unknown_variables(env) == ["COVENANCE_LIMIT_MAX_STEPS"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [("COVENANCE_LIMIT_MAX_STEPS", "COVENANCE_LIMITS_MAX_STEPS"), ("COVENANCE_HOME", None)],
)
def test_closest_variable(name: str, expected: str | None) -> None:
    assert closest_variable(name) == expected


@pytest.mark.parametrize("value", ["inf", "-inf", "nan", "Infinity", "1e999"])
@pytest.mark.parametrize("key", ["MAX_SECONDS", "MAX_COST_USD"])
def test_resolved_values_non_finite_variable_raises_config_error(key: str, value: str) -> None:
    variable = f"COVENANCE_LIMITS_{key}"

    with pytest.raises(ConfigError, match=variable):
        resolved_values(_config(), {variable: value})


@pytest.mark.parametrize("value", [float("inf"), float("nan")])
@pytest.mark.parametrize(
    ("section", "key"),
    [("limits", "max_seconds"), ("limits", "max_cost_usd"), ("judge", "max_cost_usd")],
)
def test_project_config_rejects_non_finite_limit(section: str, key: str, value: float) -> None:
    with pytest.raises(ValueError, match=key):
        _config(**{section: {key: value}})
