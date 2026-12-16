"""Wrap framework agents as plain `run(message) -> str` functions for the Python adapter.

Use in your own module, then point `vow.yaml` at the result:

    # my_agent.py
    from covenant.adapters.frameworks import langgraph_agent
    run = langgraph_agent(build_graph())      # target: my_agent:run

Covenant imports no framework. `langgraph_agent` only calls `ainvoke` or
`invoke` on the object you give it, and `openai_agent` imports `agents` when
it is called. These wrappers return the final reply only: tool calls are not
captured here (that is the tool-mock work), so such a trace reaches level 1.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Coroutine
from typing import Any

from covenant.adapters.base import AdapterError


def _text(content: Any) -> str:
    """Flatten message content: a string, or a list of text blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            block if isinstance(block, str) else str(block.get("text", ""))
            for block in content
            if isinstance(block, str) or (isinstance(block, dict) and block.get("type") == "text")
        ]
        return "".join(parts)
    raise AdapterError(f"Cannot read a reply from content of type {type(content).__name__}.")


def langgraph_agent(graph: Any) -> Callable[[str], Coroutine[Any, Any, str]]:
    """Wrap a LangGraph graph or LangChain runnable that takes and returns `messages`.

    Calls `ainvoke` when present (else `invoke` in a thread) with
    `{"messages": [("user", message)]}` and returns the last message's text.
    """

    async def run(message: str) -> str:
        payload = {"messages": [("user", message)]}
        if hasattr(graph, "ainvoke"):
            state = await graph.ainvoke(payload)
        else:
            import asyncio

            state = await asyncio.to_thread(graph.invoke, payload)
        messages = state.get("messages") if isinstance(state, dict) else None
        if not messages:
            raise AdapterError("The graph returned no `messages`; expected a messages state.")
        last = messages[-1]
        return _text(last.get("content") if isinstance(last, dict) else last.content)

    return run


def openai_agent(agent: Any) -> Callable[[str], Coroutine[Any, Any, str]]:
    """Wrap an OpenAI Agents SDK `Agent`; returns the run's `final_output` as text."""

    async def run(message: str) -> str:
        try:
            runner = importlib.import_module("agents").Runner
        except ImportError as exc:
            raise AdapterError("Install the OpenAI Agents SDK (`openai-agents`) first.") from exc
        result = await runner.run(agent, message)
        return str(result.final_output)

    return run
