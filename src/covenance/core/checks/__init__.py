"""The check engine: pure functions over a `Trace` that give verdicts (VL-16, VL-64, VL-68)."""

from __future__ import annotations

from covenance.core.checks.base import Check, CheckContext, CheckParams, Outcome
from covenance.core.checks.engine import evaluate_promise
from covenance.core.checks.registry import CheckRegistry

__all__ = [
    "Check",
    "CheckContext",
    "CheckParams",
    "CheckRegistry",
    "Outcome",
    "evaluate_promise",
]
