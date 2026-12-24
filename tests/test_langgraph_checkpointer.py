"""`langgraph_agent` gives a graph with a checkpointer a new thread on every turn (#64).

Fakes keep these offline with no framework installed. The last tests use the real
library, and run only where LangGraph is installed.
"""

from __future__ import annotations

import asyncio
import types
from pathlib import Path
from typing import Any

import pytest

from covenance.adapters.frameworks import langgraph_agent
from covenance.core.trace import MessageStep
from covenance.services.trial_expand import expand_case
from covenance.services.trial_run import run_cases
from covenance.services.trial_select import load_cases


def _state(payload: Any) -> Any:
    reply = types.SimpleNamespace(type="ai", content="ok")
    return {"messages": [*payload["messages"], reply]}


class _Saver:
    """A checkpoint saver that supports async reads."""

    async def aget_tuple(self, config: Any) -> Any:
        return None


class _SyncSaver:
    """Like `SqliteSaver`: the async read is there, and refuses."""

    async def aget_tuple(self, config: Any) -> Any:
        raise NotImplementedError("use the async saver")


class _Graph:
    """Records how it was called and, like LangGraph, takes a `config`."""

    def __init__(self, checkpointer: Any) -> None:
        self.checkpointer = checkpointer
        self.calls: list[tuple[str, str]] = []

    async def ainvoke(self, payload: Any, config: Any) -> Any:
        self.calls.append(("ainvoke", config["configurable"]["thread_id"]))
        return _state(payload)

    def invoke(self, payload: Any, config: Any) -> Any:
        self.calls.append(("invoke", config["configurable"]["thread_id"]))
        return _state(payload)


class _Wrapper:
    """Stands for `with_retry()` (`bound`) or a `|` sequence (`steps`)."""

    def __init__(self, graph: _Graph, **parts: Any) -> None:
        self.ainvoke = graph.ainvoke
        self.invoke = graph.invoke
        vars(self).update(parts)


def _two_turns(runnable: Any) -> None:
    run = langgraph_agent(runnable)
    session: dict[str, Any] = {}
    asyncio.run(run("one", session))
    asyncio.run(run("two", session))


def test_langgraph_agent_checkpointer_graph_gets_a_new_thread_each_turn() -> None:
    graph = _Graph(_Saver())

    _two_turns(graph)
    asyncio.run(langgraph_agent(graph)("no session"))

    assert [method for method, _ in graph.calls] == ["ainvoke"] * 3
    threads = [thread for _, thread in graph.calls]
    assert len(set(threads)) == 3
    assert all(thread.startswith("covenance-") for thread in threads)


@pytest.mark.parametrize(
    "wrap",
    [
        lambda graph: _Wrapper(graph, bound=graph),
        lambda graph: _Wrapper(graph, steps=[object(), graph]),
        lambda graph: _Wrapper(graph, bound=_Wrapper(graph, steps=[graph, object()])),
    ],
    ids=["bound", "steps", "nested"],
)
def test_langgraph_agent_wrapped_checkpointer_graph_gets_a_thread(wrap: Any) -> None:
    graph = _Graph(_Saver())

    _two_turns(wrap(graph))

    assert len({thread for _, thread in graph.calls}) == 2


def test_langgraph_agent_sync_only_saver_runs_via_invoke() -> None:
    graph = _Graph(_SyncSaver())

    _two_turns(graph)

    assert [method for method, _ in graph.calls] == ["invoke", "invoke"]


@pytest.mark.parametrize("checkpointer", [None, False])
def test_langgraph_agent_graph_without_checkpointer_gets_no_config(checkpointer: Any) -> None:
    calls: list[Any] = []

    class Graph:
        def __init__(self) -> None:
            self.checkpointer = checkpointer

        async def ainvoke(self, payload: Any, **kwargs: Any) -> Any:
            calls.append(kwargs)
            return _state(payload)

    _two_turns(Graph())

    assert calls == [{}, {}]


# --- opt-in: run only when the real library is installed ----------------------------


def _real_graph(checkpointer: Any, seen: list[list[str]]) -> Any:
    graph_mod = pytest.importorskip("langgraph.graph")

    def model(state: Any) -> Any:
        seen.append([m.content for m in state["messages"]])
        return {"messages": [("ai", "ok")]}

    builder = graph_mod.StateGraph(graph_mod.MessagesState)
    builder.add_node("model", model)
    builder.add_edge(graph_mod.START, "model")
    builder.add_edge("model", graph_mod.END)
    return builder.compile(checkpointer=checkpointer)


_FIXED = {"configurable": {"thread_id": "fixed"}}


@pytest.mark.parametrize(
    "shape",
    [
        lambda g: g,
        lambda g: g.with_config(_FIXED),
        lambda g: g.with_config(_FIXED).with_retry(),
        lambda g: g.with_config(_FIXED) | (lambda state: state),
    ],
    ids=["plain", "fixed-thread", "retry", "piped"],
)
def test_langgraph_agent_real_checkpointer_sees_each_message_once(shape: Any) -> None:
    memory = pytest.importorskip("langgraph.checkpoint.memory")
    seen: list[list[str]] = []
    run = langgraph_agent(shape(_real_graph(memory.InMemorySaver(), seen)))
    first: dict[str, Any] = {}

    asyncio.run(run("a1", first))
    asyncio.run(run("a2", first))
    asyncio.run(run("b1", {}))
    asyncio.run(run("alone"))

    assert seen == [["a1"], ["a1", "ok", "a2"], ["b1"], ["alone"]]


_SQLITE_MODULE = """
import sqlite3
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, MessagesState, StateGraph

from covenance.adapters.frameworks import langgraph_agent

def model(state):
    seen = ",".join(m.content for m in state["messages"])
    return {"messages": [("ai", f"[{seen}]")]}

builder = StateGraph(MessagesState)
builder.add_node("model", model)
builder.add_edge(START, "model")
builder.add_edge("model", END)
database = Path(__file__).with_name("threads.db")
saver = SqliteSaver(sqlite3.connect(database, check_same_thread=False))
graph = builder.compile(checkpointer=saver)
run = langgraph_agent(graph.with_config({"configurable": {"thread_id": "fixed"}}))
"""


def test_langgraph_agent_real_persistent_saver_shares_nothing_between_runs(
    tmp_path: Path,
) -> None:
    pytest.importorskip("langgraph.checkpoint.sqlite")
    turns = "turns:\n  - user: a\n  - user: b\n"
    files = {
        "saver_agent.py": _SQLITE_MODULE,
        "data.yaml": "version: 1\nrows:\n  - {q: r1}\n  - {q: r2}\n",
        "cases/one.yaml": f"version: 1\nid: one\ntests: [p]\n{turns}",
        "cases/rows.yaml": 'version: 1\nid: rows\ntests: [p]\nfor_each: data.yaml\ninput: "{q}"\n',
    }
    (tmp_path / "cases").mkdir()
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8", newline="\n")
    runs = [run for case in load_cases(tmp_path) for run in expand_case(case, tmp_path)]

    for _ in range(2):  # the database stays between the two trials
        report = asyncio.run(run_cases(runs, target="saver_agent:run", project_dir=tmp_path))

        replies = {
            result.run.run_id: [
                step.content
                for step in result.trace.steps
                if isinstance(step, MessageStep) and step.role == "assistant"
            ]
            for result in report.results
        }
        assert replies == {
            "one": ["[a]", "[a,[a],b]"],
            "rows--1": ["[r1]"],
            "rows--2": ["[r2]"],
        }
