"""Load third-party checks from the `covenance.checks` entry-point group.

A plugin registers an entry point whose name is the check's name and whose
target is a `Check` (or a zero-argument callable returning one). Names must be
namespaced (`acme.foo`) so they never collide with built-in checks. A plugin
that cannot be loaded is reported and its name marked unavailable, so promises
that use it come out `undecided`; it never stops the run.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Any, Protocol

from covenance.core.checks.base import Check
from covenance.core.checks.builtin import builtin_registry
from covenance.core.checks.registry import CheckRegistry

ENTRY_POINT_GROUP = "covenance.checks"


class PluginEntryPoint(Protocol):
    """The part of `importlib.metadata.EntryPoint` the loader uses."""

    @property
    def name(self) -> str: ...

    def load(self) -> Any: ...


@dataclass(frozen=True)
class PluginFailure:
    """A plugin that was skipped, with the reason."""

    name: str
    reason: str

    def __str__(self) -> str:
        return f"check plugin '{self.name}' skipped: {self.reason}"


@dataclass(frozen=True)
class LoadedChecks:
    """A registry (built-ins plus working plugins) and the plugins that failed."""

    registry: CheckRegistry
    failures: tuple[PluginFailure, ...]


def discover_entry_points() -> list[PluginEntryPoint]:
    """The installed `covenance.checks` entry points."""
    return list(entry_points(group=ENTRY_POINT_GROUP))


def load_registry(plugins: list[PluginEntryPoint] | None = None) -> LoadedChecks:
    """Build a registry of built-in checks plus every plugin that loads and is valid.

    `plugins` defaults to the installed entry points (tests pass fakes).
    """
    registry = builtin_registry()
    failures: list[PluginFailure] = []
    for entry in discover_entry_points() if plugins is None else plugins:
        reason = _add_plugin(registry, entry)
        if reason is not None:
            registry.mark_unavailable(entry.name, reason)
            failures.append(PluginFailure(entry.name, reason))
    return LoadedChecks(registry, tuple(failures))


def _add_plugin(registry: CheckRegistry, entry: PluginEntryPoint) -> str | None:
    """Register one plugin. Returns the reason it was skipped, or None on success."""
    name = entry.name
    if registry.get(name) is not None:
        return "the name is reserved or already registered"
    if name.startswith("local."):
        return "names starting with 'local.' are reserved for a project's own checks"
    if "." not in name or name.startswith(".") or name.endswith("."):
        return "plugin check names must be namespaced, like 'acme.foo'"
    try:
        loaded = entry.load()
        check = loaded() if callable(loaded) and not isinstance(loaded, Check) else loaded
    except Exception as error:  # noqa: BLE001 - third-party code may fail in any way
        return f"failed to load ({type(error).__name__}: {error})"
    if not isinstance(check, Check):
        return "the entry point is not a Check"
    if check.name != name:
        return f"the check is named '{check.name}', not '{name}'"
    registry.register(check)
    return None
