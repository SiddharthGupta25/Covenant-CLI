"""Unit tests for settings resolution: defaults, vow.yaml, environment, options (VL-08)."""

from __future__ import annotations

from typing import Any

import pytest

from covenance.core.located_error import ConfigError
from covenance.core.project_schema import ProjectConfig
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_text
from covenance.services.settings import SETTINGS, env_var_name, resolve_settings

_AGENT = "version: 1\nagent:\n  adapter: python\n  target: a.b:run\n"


def _config(extra: str = "") -> ProjectConfig:
    return validate_model(load_yaml_text(_AGENT + extra, "vow.yaml"), ProjectConfig, {1})


def _value(config: ProjectConfig, key: str) -> Any:
    section, name = key.split(".")
    return getattr(getattr(config, section), name)


# key, vow.yaml snippet, env text, env value, option value, default value, file value
_LEVELS = [
    ("run.repeat", "run: {repeat: 5}", "7", 7, 9, 1, 5),
    ("run.concurrency", "run: {concurrency: 2}", "3", 3, 4, 1, 2),
    ("limits.max_steps", "limits: {max_steps: 30}", "40", 40, 50, 20, 30),
    ("limits.max_seconds", "limits: {max_seconds: 90}", "120.5", 120.5, 200, 60, 90),
    ("limits.max_cost_usd", "limits: {max_cost_usd: 3}", "4.5", 4.5, 6.0, 2.0, 3),
    (
        "privacy.reports_include_content",
        "privacy: {reports_include_content: false}",
        "true",
        True,
        False,
        False,
        False,
    ),
    ("judge.enabled", "judge: {enabled: false}", "true", True, False, False, False),
    ("judge.provider", "judge: {provider: file-p}", "env-p", "env-p", "opt-p", None, "file-p"),
    ("judge.model", "judge: {model: file-m}", "env-m", "env-m", "opt-m", None, "file-m"),
    ("judge.max_cost_usd", "judge: {max_cost_usd: 1}", "2.5", 2.5, 3.5, None, 1),
    (
        "limits.input_per_1k",
        "limits: {input_per_1k: 1, output_per_1k: 2}",
        "0.5",
        0.5,
        0.75,
        None,
        1,
    ),
    (
        "limits.output_per_1k",
        "limits: {input_per_1k: 1, output_per_1k: 2}",
        "0.5",
        0.5,
        0.75,
        None,
        2,
    ),
]
_IDS = [row[0] for row in _LEVELS]


@pytest.mark.parametrize(("key", "_s", "_et", "_ev", "_o", "default", "_f"), _LEVELS, ids=_IDS)
def test_resolve_settings_nothing_set_gives_the_default(
    key: str, _s: str, _et: str, _ev: Any, _o: Any, default: Any, _f: Any
) -> None:
    resolved = resolve_settings(_config(), env={}, options={})

    assert _value(resolved, key) == default


@pytest.mark.parametrize(
    ("key", "snippet", "_et", "_ev", "_o", "_d", "from_file"), _LEVELS, ids=_IDS
)
def test_resolve_settings_vow_yaml_overrides_the_default(
    key: str, snippet: str, _et: str, _ev: Any, _o: Any, _d: Any, from_file: Any
) -> None:
    resolved = resolve_settings(_config(snippet), env={}, options={})

    assert _value(resolved, key) == from_file


@pytest.mark.parametrize(
    ("key", "snippet", "env_text", "from_env", "_o", "_d", "_f"), _LEVELS, ids=_IDS
)
def test_resolve_settings_environment_overrides_vow_yaml(
    key: str, snippet: str, env_text: str, from_env: Any, _o: Any, _d: Any, _f: Any
) -> None:
    env = {env_var_name(key): env_text}

    resolved = resolve_settings(_config(snippet), env=env, options={})

    assert _value(resolved, key) == from_env


@pytest.mark.parametrize(
    ("key", "snippet", "env_text", "_ev", "from_option", "_d", "_f"), _LEVELS, ids=_IDS
)
def test_resolve_settings_option_overrides_environment(
    key: str, snippet: str, env_text: str, _ev: Any, from_option: Any, _d: Any, _f: Any
) -> None:
    env = {env_var_name(key): env_text}

    resolved = resolve_settings(_config(snippet), env=env, options={key: from_option})

    assert _value(resolved, key) == from_option


def test_resolve_settings_option_not_given_falls_through_to_environment() -> None:
    env = {"COVENANCE_RUN_REPEAT": "7"}

    resolved = resolve_settings(_config("run: {repeat: 5}"), env=env, options={"run.repeat": None})

    assert resolved.run.repeat == 7


def test_resolve_settings_each_setting_is_resolved_independently() -> None:
    env = {"COVENANCE_RUN_REPEAT": "7"}
    options = {"run.concurrency": 8}

    resolved = resolve_settings(_config("limits: {max_steps: 30}"), env=env, options=options)

    assert (resolved.run.repeat, resolved.run.concurrency, resolved.limits.max_steps) == (7, 8, 30)


def test_resolve_settings_does_not_touch_the_input_or_other_fields() -> None:
    config = _config("tools: {a.b: {changes_state: true}}\n")

    resolved = resolve_settings(config, env={"COVENANCE_RUN_REPEAT": "7"}, options={})

    assert config.run.repeat == 1
    assert resolved is not config
    assert resolved.agent == config.agent
    assert resolved.tools == config.tools


def test_resolve_settings_ignores_unrelated_and_empty_environment_variables() -> None:
    env = {"PATH": "/usr/bin", "COVENANCE_UNKNOWN": "1", "COVENANCE_RUN_REPEAT": ""}

    resolved = resolve_settings(_config("run: {repeat: 5}"), env=env, options={})

    assert resolved.run.repeat == 5


def test_env_var_name_is_prefixed_upper_snake_case() -> None:
    assert (
        env_var_name("privacy.reports_include_content")
        == "COVENANCE_PRIVACY_REPORTS_INCLUDE_CONTENT"
    )


@pytest.mark.parametrize("text", ["true", "TRUE", "1", "yes", "on"])
def test_resolve_settings_environment_true_spellings(text: str) -> None:
    resolved = resolve_settings(_config(), env={"COVENANCE_JUDGE_ENABLED": text}, options={})

    assert resolved.judge.enabled is True


@pytest.mark.parametrize("text", ["false", "False", "0", "no", "off"])
def test_resolve_settings_environment_false_spellings(text: str) -> None:
    config = _config("judge: {enabled: true}")

    resolved = resolve_settings(config, env={"COVENANCE_JUDGE_ENABLED": text}, options={})

    assert resolved.judge.enabled is False


@pytest.mark.parametrize(
    ("var", "text", "fix_has"),
    [
        ("COVENANCE_RUN_REPEAT", "many", "whole number"),
        ("COVENANCE_RUN_REPEAT", "2.5", "whole number"),
        ("COVENANCE_LIMITS_MAX_SECONDS", "soon", "number"),
        ("COVENANCE_JUDGE_ENABLED", "maybe", "true or false"),
    ],
)
def test_resolve_settings_unparseable_environment_value_names_the_variable(
    var: str, text: str, fix_has: str
) -> None:
    with pytest.raises(ConfigError) as info:
        resolve_settings(_config(), env={var: text}, options={})

    error = info.value.errors[0]
    assert (error.file, error.field) == ("environment", var)
    assert fix_has in error.fix


@pytest.mark.parametrize(
    ("var", "text"),
    [
        ("COVENANCE_RUN_REPEAT", "0"),
        ("COVENANCE_RUN_CONCURRENCY", "-1"),
        ("COVENANCE_LIMITS_MAX_STEPS", "0"),
        ("COVENANCE_LIMITS_MAX_COST_USD", "-0.5"),
    ],
)
def test_resolve_settings_out_of_range_environment_value_blames_the_environment(
    var: str, text: str
) -> None:
    with pytest.raises(ConfigError) as info:
        resolve_settings(_config(), env={var: text}, options={})

    error = info.value.errors[0]
    assert (error.file, error.field) == ("environment", var)


def test_resolve_settings_out_of_range_option_blames_the_command_options() -> None:
    with pytest.raises(ConfigError) as info:
        resolve_settings(_config(), env={}, options={"run.repeat": 0})

    error = info.value.errors[0]
    assert (error.file, error.field) == ("command options", "run.repeat")


def test_resolve_settings_bad_environment_value_is_blamed_even_when_an_option_overrides_it() -> (
    None
):
    with pytest.raises(ConfigError) as info:
        resolve_settings(_config(), env={"COVENANCE_RUN_REPEAT": "0"}, options={"run.repeat": 5})

    assert info.value.errors[0].file == "environment"


def test_resolve_settings_unknown_option_key_is_a_programming_error() -> None:
    with pytest.raises(ValueError, match="run.repeats"):
        resolve_settings(_config(), env={}, options={"run.repeats": 1})


@pytest.mark.parametrize("key", sorted(SETTINGS))
def test_settings_registry_every_key_is_a_real_scalar_field_of_the_declared_type(key: str) -> None:
    value = _value(_config(), key)

    assert value is None or isinstance(value, SETTINGS[key])


def test_settings_registry_never_exposes_secrets_or_structure() -> None:
    forbidden = {"agent", "tools", "plugins", "api_key", "headers"}

    assert not any(part in forbidden for key in SETTINGS for part in key.split("."))
