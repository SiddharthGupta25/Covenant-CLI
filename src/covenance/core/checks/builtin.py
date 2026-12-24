"""The checks that ship with covenance."""

from __future__ import annotations

from covenance.core.checks.output import OUTPUT_CHECKS
from covenance.core.checks.registry import CheckRegistry
from covenance.core.checks.run import RUN_CHECKS
from covenance.core.checks.tools import TOOL_CHECKS


def builtin_registry() -> CheckRegistry:
    """A new registry holding every built-in check. Callers may add plugin checks to it."""
    registry = CheckRegistry()
    for check in (*OUTPUT_CHECKS, *TOOL_CHECKS, *RUN_CHECKS):
        registry.register(check)
    return registry
