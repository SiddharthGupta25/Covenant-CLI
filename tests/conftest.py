"""Shared fixtures."""

from __future__ import annotations

import time

import pytest
from rich.console import Console


@pytest.fixture
def fake_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make Rich consoles report a terminal, and skip real animation delays."""
    monkeypatch.setattr(Console, "is_terminal", property(lambda self: True))
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
