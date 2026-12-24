"""The `version` key every YAML file must declare (VL-05)."""

from __future__ import annotations

from collections.abc import Collection

from covenance.core.located_error import ConfigError
from covenance.core.yaml_loader import LoadedYaml

SUPPORTED_VERSIONS = frozenset({1})
"""Versions this release reads, the same for every file type."""
VERSION_KEY = "version"
_PATH = (VERSION_KEY,)


def check_version(loaded: LoadedYaml, supported: Collection[int]) -> int:
    """Return the declared version, or raise ConfigError with a fix.

    `supported` must not be empty. A boolean is not accepted as an integer,
    even though Python treats `True` as `1`.
    """
    if not supported:
        raise ValueError("supported must list at least one version")
    newest = max(supported)

    if VERSION_KEY not in loaded.data:
        raise ConfigError(
            [
                loaded.error(
                    (),
                    f"missing `{VERSION_KEY}`",
                    f"Add `{VERSION_KEY}: {newest}` at the top of the file.",
                )
            ]
        )

    value = loaded.data[VERSION_KEY]
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(
            [
                loaded.error(
                    _PATH,
                    f"`{VERSION_KEY}` must be a whole number, got {value!r}",
                    f"Write `{VERSION_KEY}: {newest}` without quotes.",
                )
            ]
        )

    if value not in supported:
        listed = ", ".join(str(v) for v in sorted(supported))
        if value > newest:
            fix = "Upgrade covenance, or set a version this release supports."
        else:
            fix = f"Change it to `{VERSION_KEY}: {newest}` and review the file for format changes."
        raise ConfigError(
            [loaded.error(_PATH, f"unsupported {VERSION_KEY} {value} (supported: {listed})", fix)]
        )
    return value
