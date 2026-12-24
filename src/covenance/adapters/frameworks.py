"""Wrap framework agents as plain `run(message) -> str` functions for the Python adapter.

Use in your own module, then point `vow.yaml` at the result:

    # my_agent.py
    from covenance.adapters.frameworks import langgraph_agent
    run = langgraph_agent(build_graph())      # target: my_agent:run

Covenance depends on no framework: each wrapper imports its library only when
the agent is called. The wrappers return the final reply and report the token
usage of the framework's model calls through `record_usage`, so do not report
those calls again yourself. A model call the wrapper sees without usage is
counted as unmetered. Tool calls are recorded only for tools wrapped with
`@tool`; without any, a trace reaches level 1.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import types
import uuid
from collections.abc import Callable, Coroutine
from typing import Any

from covenance.adapters.base import AdapterError
from covenance.adapters.recording import note_unmetered_call
from covenance.core.mocks import RunFailure
from covenance.usage import record_usage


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
        "CovenanceUsageHandler",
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


def _checkpointer(runnable: Any) -> Any:
    """The checkpoint saver a runnable runs with, or `None`.

    `with_retry()` hides the graph behind `bound` and `|` behind `steps`. A graph
    called from inside a plain function cannot be found.
    """
    saver = getattr(runnable, "checkpointer", None)
    if saver is not None and saver is not False:
        return saver
    bound = getattr(runnable, "bound", None)
    steps = getattr(runnable, "steps", None)
    inner = [bound] if bound is not None else steps if isinstance(steps, list) else []
    return next((found for part in inner if (found := _checkpointer(part)) is not None), None)


async def _is_sync_only(saver: Any, thread: dict[str, str]) -> bool:
    """Whether the saver refuses async use, as `SqliteSaver` does.

    Found by reading the still empty thread: retrying a failed `ainvoke` with
    `invoke` could run the graph's tools twice.
    """
    read = getattr(saver, "aget_tuple", None)
    if read is None:
        return False
    try:
        await read({"configurable": dict(thread)})
    except NotImplementedError:
        return True
    return False


_HISTORY_KEY = "covenance.messages"


def langgraph_agent(graph: Any) -> Callable[..., Coroutine[Any, Any, str]]:
    """Wrap a LangGraph graph or LangChain runnable that takes and returns `messages`.

    The wrapper is `run(message, session=None)`. It calls `ainvoke` when present
    (else `invoke` in a thread) with the conversation so far plus
    `("user", message)`, and returns the last message's text.

    The returned `messages` are kept in `session` as the conversation so far, so
    the graph must return all of it, not only what the turn added. No other state
    key carries over. A turn that raises leaves the earlier history as it was.

    A graph with a checkpointer gets a new `thread_id` on every call, over any
    the project fixed, so the saver never adds to or shares a history. A saver
    without async support is run through `invoke`.
    """

    async def run(message: str, session: dict[str, Any] | None = None) -> str:
        history = [] if session is None else session.get(_HISTORY_KEY, [])
        payload = {"messages": [*history, ("user", message)]}
        extra = _langchain_config(graph)
        use_async = hasattr(graph, "ainvoke")
        saver = _checkpointer(graph)
        if saver is not None:
            thread = {"thread_id": f"covenance-{uuid.uuid4().hex}"}
            extra.setdefault("config", {})["configurable"] = thread
            use_async = use_async and not await _is_sync_only(saver, thread)
        if use_async:
            state = await graph.ainvoke(payload, **extra)
        else:
            state = await asyncio.to_thread(graph.invoke, payload, **extra)
        messages = state.get("messages") if isinstance(state, dict) else None
        if not messages:
            raise AdapterError("The graph returned no `messages`; expected a messages state.")
        last = messages[-1]
        reply = _text(last.get("content") if isinstance(last, dict) else last.content)
        if session is not None:  # only once the turn is known to be readable
            session[_HISTORY_KEY] = list(messages)
        return reply

    return run


class _RunUsage:
    """Reports an OpenAI Agents run's cumulative usage as it grows.

    The total is used, not each response: agents used as tools add to it without
    calling the outer run's hooks. The hooks still tell which of the outer run's
    own calls gave no usage.
    """

    def __init__(self) -> None:
        self._input = 0
        self._output = 0
        self._unanswered = 0
        self.context: Any = None
        """The run's context once known; its `usage` is the shared running total."""

    def start(self, context: Any) -> None:
        self.context = context
        self._unanswered += 1

    def end(self, context: Any, response: Any) -> None:
        self.context = context
        self._unanswered -= 1
        usage = getattr(response, "usage", None)
        if not (getattr(usage, "input_tokens", 0) or getattr(usage, "output_tokens", 0)):
            note_unmetered_call()  # the SDK fills in zeros when a provider reports nothing
        self.report(context.usage)

    def settle(self) -> None:
        """Count the calls that never answered and report what the total still holds."""
        for _ in range(self._unanswered):
            note_unmetered_call()
        self._unanswered = 0
        if self.context is not None:
            self.report(self.context.usage)

    def report(self, usage: Any) -> None:
        input_tokens = max(usage.input_tokens - self._input, 0)
        output_tokens = max(usage.output_tokens - self._output, 0)
        # Counted before reporting: `record_usage` raises past the cost limit.
        self._input += input_tokens
        self._output += output_tokens
        record_usage(input_tokens=input_tokens, output_tokens=output_tokens)


def _openai_hooks(base: type, usage: _RunUsage) -> Any:
    """A `RunHooks` that reports usage after every model call."""

    async def on_llm_start(self: Any, context: Any, *args: Any) -> None:
        usage.start(context)

    async def on_llm_end(self: Any, context: Any, agent: Any, response: Any) -> None:
        usage.end(context, response)

    # `RunHooks` is a generic alias in the SDK, which `type()` cannot subclass.
    return types.new_class(
        "CovenanceUsageHooks",
        (base,),
        exec_body=lambda body: body.update(on_llm_start=on_llm_start, on_llm_end=on_llm_end),
    )()


_ITEMS_KEY = "covenance.input_items"  # its own key: items are not LangChain messages


def openai_agent(agent: Any) -> Callable[..., Coroutine[Any, Any, str]]:
    """Wrap an OpenAI Agents SDK `Agent`; returns the run's `final_output` as text.

    The wrapper is `run(message, session=None)`. The run's `to_input_list()` is
    kept in `session` and sent before the next turn's message; with no history
    the message is passed as a plain string. Every turn starts at `agent`, also
    after a handoff. A turn that raises leaves the earlier history as it was.
    """

    async def run(message: str, session: dict[str, Any] | None = None) -> str:
        try:
            sdk = importlib.import_module("agents")
        except ImportError as exc:
            raise AdapterError("Install the OpenAI Agents SDK (`openai-agents`) first.") from exc
        usage = _RunUsage()
        hooks_base = getattr(sdk, "RunHooks", None)
        extra = {} if hooks_base is None else {"hooks": _openai_hooks(hooks_base, usage)}
        history = [] if session is None else session.get(_ITEMS_KEY, [])
        prompt = [*history, {"role": "user", "content": message}] if history else message
        try:
            result = await sdk.Runner.run(agent, prompt, **extra)
        except BaseException:  # includes the cancellation of a timed-out run
            # The cost limit is already on the recorder; keep the agent's own error.
            with contextlib.suppress(RunFailure):
                usage.settle()
            raise
        usage.context = getattr(result, "context_wrapper", usage.context)
        usage.settle()
        reply = str(result.final_output)
        if session is not None:  # only once the turn is known to have succeeded
            session[_ITEMS_KEY] = result.to_input_list()
        return reply

    return run
