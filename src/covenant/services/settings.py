"""Settings resolution (VL-08): defaults, `vow.yaml`, environment, command options.

The model defaults and the validated `vow.yaml` arrive together in a
`ProjectConfig`. This module layers the environment and then the command
options on top. It is pure: the environment is passed in, never read here.

Only the scalar settings in `SETTINGS` can be overridden. Secrets, the agent
and lists are not, so no override path can carry a secret.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from pydantic import ValidationError

from covenant.core.located_error import ConfigError, LocatedError
from covenant.core.project_schema import ProjectConfig

ENV_PREFIX = "COVENANT_"
ENV_SOURCE = "environment"
OPTIONS_SOURCE = "command options"

# Dotted setting key -> Python type of its value.
SETTINGS: dict[str, type] = {
    "limits.max_steps": int,
    "limits.max_seconds": float,
    "limits.max_cost_usd": float,
    "limits.input_per_1k": float,
    "limits.output_per_1k": float,
    "run.repeat": int,
    "run.concurrency": int,
    "explain.context_steps": int,
    "privacy.reports_include_content": bool,
    "judge.enabled": bool,
    "judge.provider": str,
    "judge.model": str,
    "judge.max_cost_usd": float,
}

_TRUE = frozenset({"true", "1", "yes", "on"})
_FALSE = frozenset({"false", "0", "no", "off"})
_RANGE_FIX = "Use a value within the documented range for this setting."


def env_var_name(key: str) -> str:
    """The environment variable for a setting, e.g. `COVENANT_RUN_REPEAT`."""
    return ENV_PREFIX + key.replace(".", "_").upper()


def _coerce(text: str, kind: type) -> Any:
    """Parse environment text into `kind`; raise ValueError carrying the fix text."""
    value = text.strip()
    if kind is bool:
        lowered = value.lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        raise ValueError("Use true or false.")
    if kind is int:
        try:
            return int(value)
        except ValueError:
            raise ValueError("Use a whole number.") from None
    if kind is float:
        try:
            return float(value)
        except ValueError:
            raise ValueError("Use a number.") from None
    return value


def _environment_overrides(env: Mapping[str, str]) -> tuple[dict[str, Any], list[LocatedError]]:
    values: dict[str, Any] = {}
    problems: list[LocatedError] = []
    for key, kind in SETTINGS.items():
        var = env_var_name(key)
        text = env.get(var, "")
        if not text.strip():
            continue
        try:
            values[key] = _coerce(text, kind)
        except ValueError as exc:
            problems.append(
                LocatedError(
                    ENV_SOURCE, f"`{var}` is not valid: {text!r}.", field=var, fix=str(exc)
                )
            )
    return values, problems


def _apply(
    config: ProjectConfig,
    overrides: Mapping[str, Any],
    source: str,
    name_of: Callable[[str], str],
) -> ProjectConfig:
    """Layer `overrides` on `config`, blaming `source` for anything that no longer validates."""
    if not overrides:
        return config
    data = config.model_dump()
    for key, value in overrides.items():
        section, setting = key.split(".")
        data[section][setting] = value
    try:
        return ProjectConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(
            [
                LocatedError(
                    source,
                    str(error["msg"]),
                    field=name_of(".".join(str(part) for part in error["loc"][:2])),
                    fix=_RANGE_FIX,
                )
                for error in exc.errors(include_url=False, include_input=False)
            ]
        ) from exc


def resolve_settings(
    config: ProjectConfig, env: Mapping[str, str], options: Mapping[str, Any]
) -> ProjectConfig:
    """Return `config` with the environment, then the command options, applied.

    `options` maps dotted setting keys to values; `None` means "not given" and
    is skipped. An unknown key is a bug in the caller and raises ValueError.
    Bad override values raise ConfigError naming the variable or option.
    """
    unknown = sorted(key for key in options if key not in SETTINGS)
    if unknown:
        raise ValueError(f"Unknown setting: {', '.join(unknown)}")
    env_values, problems = _environment_overrides(env)
    if problems:
        raise ConfigError(problems)
    with_env = _apply(config, env_values, ENV_SOURCE, env_var_name)
    given = {key: value for key, value in options.items() if value is not None}
    return _apply(with_env, given, OPTIONS_SOURCE, lambda key: key)
