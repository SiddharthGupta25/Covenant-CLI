"""Tests for the connection level an adapter reports (VL-33)."""

from __future__ import annotations

import pytest

from covenance.core.levels import derive_level


@pytest.mark.parametrize(
    ("instrumented", "controlled", "level"),
    [
        (False, False, 1),
        (True, False, 2),
        (True, True, 3),
        (False, True, 1),  # mocks without a recorded @tool control nothing
    ],
)
def test_derive_level_from_adapter_facts(instrumented: bool, controlled: bool, level: int) -> None:
    assert derive_level(instrumented=instrumented, controlled=controlled) == level
