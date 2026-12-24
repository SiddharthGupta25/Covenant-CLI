"""The connection level the Python adapter reports (VL-33)."""

from __future__ import annotations

import asyncio
import textwrap
from pathlib import Path

import pytest

from covenance.adapters.python_adapter import PythonAdapter
from covenance.core.case_schema import MockSpec, ToolMock

_TOOL_AGENT = """\
from covenance import tool

@tool(changes_state=False, name="lookup")
def lookup(x):
    return {"real": x}

def run(message):
    return "done"
"""

_PLAIN_AGENT = """\
def run(message):
    return "done"
"""

_MOCK: dict[str, MockSpec] = {"lookup": ToolMock.model_validate({"result": {"ok": True}})}
_ALL_LIVE: dict[str, MockSpec] = {"lookup": "live"}


def _adapter(root: Path, source: str, mocks: dict[str, MockSpec] | None) -> PythonAdapter:
    (root / "lvl_agent.py").write_text(textwrap.dedent(source), encoding="utf-8")
    return PythonAdapter("lvl_agent:run", root, mocks=mocks)


@pytest.mark.parametrize(
    ("source", "mocks", "level"),
    [
        (_PLAIN_AGENT, None, 1),
        (_PLAIN_AGENT, _MOCK, 1),  # mocks on an agent that records nothing control nothing
        (_TOOL_AGENT, None, 2),
        (_TOOL_AGENT, _MOCK, 3),
        (_TOOL_AGENT, {}, 3),  # mocked mode with nothing mocked: every call would fail the run
        (_TOOL_AGENT, _ALL_LIVE, 2),  # every tool passes through: observed, not controlled
        (_TOOL_AGENT, {**_MOCK, "other": "live"}, 3),
    ],
)
def test_level_after_a_run_reflects_recording_and_mocks(
    tmp_path: Path, source: str, mocks: dict[str, MockSpec] | None, level: int
) -> None:
    adapter = _adapter(tmp_path, source, mocks)

    asyncio.run(adapter.run("hi"))

    assert adapter.level == level


def test_level_before_any_run_is_unknown_so_answers() -> None:
    adapter = PythonAdapter("lvl_agent:run", Path("."), mocks=_MOCK)

    assert adapter.level == 1
