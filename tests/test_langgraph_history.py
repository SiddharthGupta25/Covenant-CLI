"""`langgraph_agent` carries the conversation across the turns of a case (#60).

Fakes keep these offline with no framework installed. The last test uses the real
library with a scripted node, and runs only where LangGraph is installed.
"""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from covenance.adapters.base import AdapterError
from covenance.adapters.frameworks import langgraph_agent
from covenance.core.trace import MessageStep
from covenance.services.trial_expand import expand_case
from covenance.services.trial_run import run_cases
from covenance.services.trial_select import load_cases


def _message(kind: str, content: str) -> Any:
    return types.SimpleNamespace(type=kind, content=content)


class _Graph:
    """Appends a tool call, its result and a reply, as a messages reducer would."""

    def __init__(self) -> None:
        self.seen: list[list[Any]] = []

    def _step(self, payload: Any) -> Any:
        messages = list(payload["messages"])
        self.seen.append(list(messages))
        text = messages[-1][1]
        if text == "explode":
            raise RuntimeError("graph failed")
        if text == "silent":
            return {}
        turn = [_message("human", text)]
        turn += [_message(kind, f"{kind}:{text}") for kind in ("ai", "tool", "ai")]
        return {"messages": [*messages[:-1], *turn]}


class _AsyncGraph(_Graph):
    async def ainvoke(self, payload: Any) -> Any:
        return self._step(payload)


class _InvokeOnlyGraph(_Graph):
    def invoke(self, payload: Any) -> Any:
        return self._step(payload)


def _kinds(messages: list[Any]) -> list[str]:
    return [m[0] if isinstance(m, tuple) else m.type for m in messages]


@pytest.mark.parametrize("graph_type", [_AsyncGraph, _InvokeOnlyGraph])
def test_langgraph_agent_second_turn_receives_the_first_turn(graph_type: type[_Graph]) -> None:
    graph = graph_type()
    run = langgraph_agent(graph)
    session: dict[str, Any] = {}

    asyncio.run(run("one", session))
    reply = asyncio.run(run("two", session))

    assert reply == "ai:two"
    assert _kinds(graph.seen[1]) == ["human", "ai", "tool", "ai", "user"]
    assert [m.content for m in graph.seen[1][:-1]] == ["one", "ai:one", "tool:one", "ai:one"]
    assert graph.seen[1][-1] == ("user", "two")
    assert all(key.startswith("covenance.") for key in session)


@pytest.mark.parametrize("bad_turn, error", [("explode", RuntimeError), ("silent", AdapterError)])
def test_langgraph_agent_failed_turn_keeps_earlier_history(
    bad_turn: str, error: type[Exception]
) -> None:
    graph = _AsyncGraph()
    run = langgraph_agent(graph)
    session: dict[str, Any] = {}
    asyncio.run(run("one", session))

    with pytest.raises(error):
        asyncio.run(run(bad_turn, session))
    asyncio.run(run("two", session))

    assert graph.seen[2][:-1] == graph.seen[1][:-1]
    assert len(graph.seen[2]) == 5


def test_langgraph_agent_without_session_sends_one_message_each_call() -> None:
    graph = _AsyncGraph()
    run = langgraph_agent(graph)

    asyncio.run(run("one"))
    asyncio.run(run("two"))

    assert graph.seen == [[("user", "one")], [("user", "two")]]


# --- through the trial engine -------------------------------------------------------


_MODULE = """
from types import SimpleNamespace

from covenance.adapters.frameworks import langgraph_agent

class Runnable:
    pass

class Graph(Runnable):
    async def ainvoke(self, payload, config):
        messages = list(payload["messages"])
        for handler in config["callbacks"]:
            usage = {"input_tokens": 10, "output_tokens": 2}
            reported = SimpleNamespace(usage_metadata=usage)
            silent = SimpleNamespace(usage_metadata=None)
            result = [[SimpleNamespace(message=reported)], [SimpleNamespace(message=silent)]]
            handler.on_llm_end(SimpleNamespace(generations=result))
        reply = SimpleNamespace(content=f"seen {len(messages)}")
        return {"messages": [*messages, reply]}

run = langgraph_agent(Graph())
"""


def test_langgraph_agent_trial_runs_never_share_history_and_record_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = types.SimpleNamespace(BaseCallbackHandler=object, Runnable=object)
    monkeypatch.setitem(sys.modules, "langchain_core.callbacks", fake)
    monkeypatch.setitem(sys.modules, "langchain_core.runnables", fake)
    turns = "turns:\n  - user: a\n  - user: b\n"
    files = {
        "history_agent.py": _MODULE,
        "data.yaml": "version: 1\nrows:\n  - {q: a}\n  - {q: b}\n",
        "cases/one.yaml": f"version: 1\nid: one\ntests: [p]\n{turns}",
        "cases/rows.yaml": 'version: 1\nid: rows\ntests: [p]\nfor_each: data.yaml\ninput: "{q}"\n',
        "cases/two.yaml": f"version: 1\nid: two\ntests: [p]\n{turns}",
    }
    (tmp_path / "cases").mkdir()
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8", newline="\n")
    runs = [run for case in load_cases(tmp_path) for run in expand_case(case, tmp_path)]

    report = asyncio.run(run_cases(runs, target="history_agent:run", project_dir=tmp_path))

    outcomes = {}
    for result in report.results:
        steps = result.trace.steps
        replies = [s.content for s in steps if isinstance(s, MessageStep) and s.role == "assistant"]
        usage = result.trace.usage
        tokens = (usage.input_tokens, usage.output_tokens, usage.unmetered_calls)
        outcomes[result.run.run_id] = (replies, tokens)
    two_turns = (["seen 1", "seen 3"], (20, 4, 2))
    one_turn = (["seen 1"], (10, 2, 1))
    assert outcomes == {
        "one": two_turns,
        "rows--1": one_turn,
        "rows--2": one_turn,
        "two": two_turns,
    }


# --- opt-in: run only when the real library is installed ----------------------------


def test_langgraph_agent_real_graph_second_turn_sees_tool_history() -> None:
    graph_mod = pytest.importorskip("langgraph.graph")
    messages = pytest.importorskip("langchain_core.messages")
    seen: list[list[str]] = []

    def model(state: Any) -> Any:
        last = state["messages"][-1]
        if last.type != "human":
            return {"messages": [messages.AIMessage(content="ok")]}
        seen.append([m.type for m in state["messages"]])
        call = {"name": "t", "args": {}, "id": f"call-{len(seen)}"}
        return {"messages": [messages.AIMessage(content="", tool_calls=[call])]}

    def tool(state: Any) -> Any:
        call_id = state["messages"][-1].tool_calls[0]["id"]
        return {"messages": [messages.ToolMessage(content="r", tool_call_id=call_id)]}

    builder = graph_mod.StateGraph(graph_mod.MessagesState)
    builder.add_node("model", model)
    builder.add_node("tool", tool)
    builder.add_edge(graph_mod.START, "model")
    builder.add_conditional_edges(
        "model", lambda s: "tool" if s["messages"][-1].tool_calls else graph_mod.END
    )
    builder.add_edge("tool", "model")
    run = langgraph_agent(builder.compile())
    session: dict[str, Any] = {}

    asyncio.run(run("one", session))
    asyncio.run(run("two", session))

    assert seen == [["human"], ["human", "ai", "tool", "ai", "human"]]
