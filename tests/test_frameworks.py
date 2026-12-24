"""Tests for the framework wrappers, using fakes: no framework is installed or imported."""

from __future__ import annotations

import asyncio
import inspect
import sys
import textwrap
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from covenance.adapters.base import AdapterError
from covenance.adapters.frameworks import langgraph_agent, openai_agent
from covenance.adapters.python_adapter import PythonAdapter


@dataclass
class _Msg:
    content: Any


class _AsyncGraph:
    def __init__(self, state: Any) -> None:
        self.state = state
        self.payload: Any = None

    async def ainvoke(self, payload: Any) -> Any:
        self.payload = payload
        return self.state


class _SyncGraph:
    def invoke(self, payload: Any) -> Any:
        return {"messages": [*payload["messages"], _Msg("sync reply")]}


def test_langgraph_agent_async_graph_returns_last_message_text() -> None:
    graph = _AsyncGraph({"messages": [_Msg("q"), _Msg("answer")]})

    reply = asyncio.run(langgraph_agent(graph)("hi"))

    assert reply == "answer"
    assert graph.payload == {"messages": [("user", "hi")]}


def test_langgraph_agent_sync_graph_runs_via_invoke() -> None:
    assert asyncio.run(langgraph_agent(_SyncGraph())("hi")) == "sync reply"


def test_langgraph_agent_joins_text_blocks_and_skips_other_blocks() -> None:
    blocks = [{"type": "text", "text": "a"}, {"type": "tool_use", "id": "x"}, "b"]
    graph = _AsyncGraph({"messages": [_Msg(blocks)]})

    assert asyncio.run(langgraph_agent(graph)("hi")) == "ab"


@pytest.mark.parametrize("state", [{}, {"messages": []}, "nope", {"messages": [_Msg(3)]}])
def test_langgraph_agent_unreadable_state_raises_adapter_error(state: Any) -> None:
    with pytest.raises(AdapterError):
        asyncio.run(langgraph_agent(_AsyncGraph(state))("hi"))


def test_openai_agent_returns_final_output(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, str]] = []

    class Runner:
        @staticmethod
        async def run(agent: Any, message: str) -> Any:
            calls.append((agent, message))
            return types.SimpleNamespace(final_output=42)

    monkeypatch.setitem(sys.modules, "agents", types.SimpleNamespace(Runner=Runner))

    reply = asyncio.run(openai_agent("AGENT")("hi"))

    assert reply == "42"
    assert calls == [("AGENT", "hi")]


def test_openai_agent_sdk_missing_raises_adapter_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "agents", None)  # makes `import agents` fail

    with pytest.raises(AdapterError, match="openai-agents"):
        asyncio.run(openai_agent("AGENT")("hi"))


# --- end to end through the Python adapter ------------------------------------------


_WRAPPED_MODULE = """
from types import SimpleNamespace
from covenance.adapters.frameworks import langgraph_agent, openai_agent

class Graph:
    async def ainvoke(self, payload):
        if payload["messages"][0][1] == "explode":
            raise RuntimeError("graph failed")
        return {"messages": [SimpleNamespace(content="pong")]}

run = langgraph_agent(Graph())
"""


def test_wrapper_runs_through_python_adapter_into_a_trace(tmp_path: Path) -> None:
    (tmp_path / "wrapped.py").write_text(_WRAPPED_MODULE, encoding="utf-8")

    trace = asyncio.run(PythonAdapter("wrapped:run", tmp_path).run("ping"))

    assert [(s.role, s.content) for s in trace.steps] == [("user", "ping"), ("assistant", "pong")]  # type: ignore[union-attr]
    assert trace.errors == []


def test_wrapper_framework_error_is_recorded_in_trace(tmp_path: Path) -> None:
    (tmp_path / "wrapped.py").write_text(_WRAPPED_MODULE, encoding="utf-8")

    trace = asyncio.run(PythonAdapter("wrapped:run", tmp_path).run("explode"))

    assert [(e.kind, e.message) for e in trace.errors] == [("RuntimeError", "graph failed")]


def test_openai_agent_runner_error_is_recorded_in_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Runner:
        @staticmethod
        async def run(agent: Any, message: str) -> Any:
            raise TimeoutError("model timed out")

    monkeypatch.setitem(sys.modules, "agents", types.SimpleNamespace(Runner=Runner))
    (tmp_path / "oa.py").write_text(
        textwrap.dedent(
            "from covenance.adapters.frameworks import openai_agent\nrun = openai_agent(object())\n"
        ),
        encoding="utf-8",
    )

    trace = asyncio.run(PythonAdapter("oa:run", tmp_path).run("hi"))

    assert [e.kind for e in trace.errors] == ["TimeoutError"]


# --- opt-in: run only when the real library is installed ----------------------------


def test_langgraph_agent_real_langgraph_graph_replies() -> None:
    graph_mod = pytest.importorskip("langgraph.graph")
    builder = graph_mod.StateGraph(graph_mod.MessagesState)
    builder.add_node("reply", lambda state: {"messages": [("assistant", "pong")]})
    builder.add_edge(graph_mod.START, "reply")
    builder.add_edge("reply", graph_mod.END)

    assert asyncio.run(langgraph_agent(builder.compile())("ping")) == "pong"


def test_openai_agent_real_sdk_runner_matches_expected_shape() -> None:
    agents = pytest.importorskip("agents")  # no model call: only the API shape we rely on

    params = list(inspect.signature(agents.Runner.run).parameters)

    assert inspect.iscoroutinefunction(agents.Runner.run)
    assert params[:2] == ["starting_agent", "input"]
