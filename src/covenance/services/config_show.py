"""`vow config show`: the resolved settings, safe to print (VL-10).

Secret references are shown as written, with whether an `env:` variable is set;
the secret itself is never put in a row. Every other value has API keys, tokens
and passwords it recognises masked, then goes through `privacy.redact`. Reads
`vow.yaml` only: no project code is imported, no keyring is opened and nothing is written.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from covenance.core.exit_codes import UsageError
from covenance.core.project_schema import ProjectConfig
from covenance.core.redaction import Redactor, mask_secrets
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_file
from covenance.services.lint import SUPPORTED_VERSIONS, VOW_FILE
from covenance.services.settings import SettingValue, resolved_values

_ENV_REF = "env:"
NOT_USED = "not used yet"
# Accepted in `vow.yaml` but read by no command. Remove an entry when one reads it.
_UNUSED = (("run",), ("judge",), ("plugins",), ("privacy", "reports_include_content"))


def show_config(project_dir: Path, env: Mapping[str, str]) -> list[dict[str, Any]]:
    """One `{setting, value, source, note}` row per setting, in `vow.yaml` schema order.

    `note` is `not used yet` for a setting that has no effect, else empty.

    Raises `UsageError` (exit 3) without a `vow.yaml`, and `ConfigError`
    (exit 3) for an invalid file or environment value.
    """
    path = project_dir / VOW_FILE
    if not path.is_file():
        raise UsageError(f"No {VOW_FILE} in {project_dir}. Run `vow init` first.")
    config = validate_model(load_yaml_file(path, VOW_FILE), ProjectConfig, SUPPORTED_VERSIONS)
    values = resolved_values(config, env)
    rules = config.privacy.redact
    redactor = Redactor(rules.fields, rules.patterns)
    return [
        {
            "setting": value.key,
            "value": _safe(value, redactor, env),
            "source": value.source,
            "note": NOT_USED if _is_unused(value.path) else "",
        }
        for value in values
    ]


def _is_unused(path: tuple[str, ...]) -> bool:
    return any(path[: len(prefix)] == prefix for prefix in _UNUSED)


def _is_secret_ref(path: tuple[str, ...]) -> bool:
    return path == ("judge", "api_key") or (len(path) > 2 and path[:2] == ("agent", "headers"))


def _safe(setting: SettingValue, redactor: Redactor, env: Mapping[str, str]) -> Any:
    """The value of `setting` as it may be shown."""
    value = setting.value
    if _is_secret_ref(setting.path):
        if value is None or not value.startswith(_ENV_REF):
            return value
        state = "set" if env.get(value.removeprefix(_ENV_REF), "").strip() else "not set"
        return f"{value} ({state})"
    # Redact it where it sits in the document, so `privacy.redact.fields` applies
    # to any key on the way. A pattern may mask a key, so unwrap by position.
    document: Any = mask_secrets(value)
    for name in reversed(setting.path):
        document = {name: document}
    document = redactor.value(document)
    for _ in setting.path:
        if not isinstance(document, dict):
            break
        document = next(iter(document.values()))
    return document
