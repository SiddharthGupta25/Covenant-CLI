"""The set of known check types, keyed by name."""

from __future__ import annotations

from typing import Any

from covenance.core.checks.base import Check


class CheckRegistry:
    """Maps a check `type` to its `Check`. Names are unique."""

    def __init__(self) -> None:
        self._checks: dict[str, Check[Any]] = {}
        self._unavailable: dict[str, str] = {}

    def register(self, check: Check[Any]) -> None:
        """Add a check. A name already in use raises `ValueError`."""
        if check.name in self._checks:
            raise ValueError(f"A check named '{check.name}' is already registered.")
        self._checks[check.name] = check

    def get(self, name: str) -> Check[Any] | None:
        """The check called `name`, or None."""
        return self._checks.get(name)

    def names(self) -> list[str]:
        """All registered names, sorted."""
        return sorted(self._checks)

    def mark_unavailable(self, name: str, reason: str) -> None:
        """Record that a check called `name` exists but could not be loaded, and why."""
        self._unavailable[name] = reason

    def unavailable_reason(self, name: str) -> str | None:
        """Why `name` could not be loaded, or None if it was never marked unavailable."""
        return self._unavailable.get(name)
