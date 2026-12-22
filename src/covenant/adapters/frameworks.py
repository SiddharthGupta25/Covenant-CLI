"""Wrap framework agents as plain `run(message) -> str` functions for the Python adapter.

Use in your own module, then point `vow.yaml` at the result:

    # my_agent.py
    from covenant.adapters.frameworks import langgraph_agent
    run = langgraph_agent(build_graph())      # target: my_agent:run

Covenant depends on no framework: each wrapper imports its library only when
the agent is called. The wrappers return the final reply and report the token
usage of the framework's model calls through `record_usage`, so do not report
those calls again yourself. A model call the wrapper sees without usage is
counted as unmetered. Tool calls are recorded only for tools wrapped with
`@tool`; without any, a trace reaches level 1.
"""

from __future__ import annotations

import asyncio
import importlib
import types
from collections.abc import Callable, Coroutine
from typing import Any

from covenant.adapters.base import AdapterError
from covenant.adapters.recording import note_unmetered_call
from covenant.usage import record_usage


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


def _record_llm_result(response: Any) -> None:
    """Report the usage of one LangChain model call, or count it as unmetered.

    Only the first generation of each prompt is read: with several, each repeats
    the usage of the whole call.
    """
    for batch in response.generations:
        message = getattr(batch[0], "message", None) if batch else None
        usage = getattr(message, "usage_metadata", None)
        if usage:
            record_usage(
                input_tokens=usage.get("input_tokens") or 0,
                output_tokens=usage.get("output_tokens") or 0,
            )
        else:
            note_unmetered_call()


def _langchain_config(graph: Any) -> dict[str, Any]:
    """Keyword arguments that make a LangChain runnable report its usage.

    Empty for anything that is not a runnable, which keeps the plain
    `invoke(payload)` contract for other objects.
    """
    try:
        callbacks = importlib.import_module("langchain_core.callbacks")
        runnables = importlib.import_module("langchain_core.runnables")
    except ImportError:
        return {}
    if not isinstance(graph, runnables.Runnable):
        return {}

    def on_llm_end(self: Any, response: Any, **kwargs: Any) -> None:
        _record_llm_result(response)

    def on_llm_error(self: Any, error: BaseException, **kwargs: Any) -> None:
        note_unmetered_call()  # a failed call may still have been billed

    handler = type(
        "CovenantUsageHandler",
        (callbacks.BaseCallbackHandler,),
        # Without `raise_error` LangChain swallows the cost limit; `run_inline`
        # keeps the call in the context that holds the run's recorder.
        {
            "on_llm_end": on_llm_end,
            "on_llm_error": on_llm_error,
            "raise_error": True,
            "run_inline": True,
        },
    )()
    return {"config": {"callbacks": [handler]}}


def langgraph_agent(graph: Any) -> Callable[[str], Coroutine[Any, Any, str]]:
    """Wrap a LangGraph graph or LangChain runnable that takes and returns `messages`.

    Calls `ainvoke` when present (else `invoke` in a thread) with
    `{"messages": [("user", message)]}` and returns the last message's text.
    """

    async def run(message: str) -> str:
        payload = {"messages": [("user", message)]}
        extra = _langchain_config(graph)
        if hasattr(graph, "ainvoke"):
            state = await graph.ainvoke(payload, **extra)
        else:
            state = await asyncio.to_thread(graph.invoke, payload, **extra)
        messages = state.get("messages") if isinstance(state, dict) else None
        if not messages:
            raise AdapterError("The graph returned no `messages`; expected a messages state.")
        last = messages[-1]
        return _text(last.get("content") if isinstance(last, dict) else last.content)

    return run


class _RunUsage:
    """Reports an OpenAI Agents run's cumulative usage as it grows.

    The total is used, not each response: agents used as tools add to it without
    calling the outer run's hooks.
    """

    def __init__(self) -> None:
        self._input = 0
        self._output = 0

    def report(self, usage: Any) -> None:
        input_tokens = max(usage.input_tokens - self._input, 0)
        output_tokens = max(usage.output_tokens - self._output, 0)
        # Counted before reporting: `record_usage` raises past the cost limit.
        self._input += input_tokens
        self._output += output_tokens
        record_usage(input_tokens=input_tokens, output_tokens=output_tokens)


def _openai_hooks(base: type, usage: _RunUsage) -> Any:
    """A `RunHooks` that reports usage after every model call."""

    async def on_llm_end(self: Any, context: Any, agent: Any, response: Any) -> None:
        usage.report(context.usage)

    # `RunHooks` is a generic alias in the SDK, which `type()` cannot subclass.
    return types.new_class(
        "CovenantUsageHooks", (base,), exec_body=lambda body: body.update(on_llm_end=on_llm_end)
    )()


def openai_agent(agent: Any) -> Callable[[str], Coroutine[Any, Any, str]]:
    """Wrap an OpenAI Agents SDK `Agent`; returns the run's `final_output` as text."""

    async def run(message: str) -> str:
        try:
            sdk = importlib.import_module("agents")
        except ImportError as exc:
            raise AdapterError("Install the OpenAI Agents SDK (`openai-agents`) first.") from exc
        usage = _RunUsage()
        hooks_base = getattr(sdk, "RunHooks", None)
        extra = {} if hooks_base is None else {"hooks": _openai_hooks(hooks_base, usage)}
        result = await sdk.Runner.run(agent, message, **extra)
        context = getattr(result, "context_wrapper", None)
        if context is not None:
            usage.report(context.usage)
        return str(result.final_output)

    return run
