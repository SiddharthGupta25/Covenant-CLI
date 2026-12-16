"""Tests for the framework wrappers, using fakes: no framework is installed or imported."""

from __future__ import annotations

import asyncio
import sys
import types
from dataclasses import dataclass
from typing import Any

import pytest

from covenant.adapters.base import AdapterError
from covenant.adapters.frameworks import langgraph_agent, openai_agent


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
