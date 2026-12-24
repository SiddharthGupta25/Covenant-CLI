"""The framework wrappers report token usage (VL-25).

The fakes keep CI offline with no framework installed. The tests at the end use the real
libraries with fake models, and run only where those libraries are installed.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import types
from collections.abc import Awaitable, Callable
from typing import Any, Generic, TypeVar

import pytest

from covenance.adapters.frameworks import langgraph_agent, openai_agent
from covenance.adapters.recording import RunRecorder, recording
from covenance.core.limits import CostLimit, CostLimitError, RunBudget


def _record(wrapped: Callable[[str], Awaitable[str]], recorder: RunRecorder) -> None:
    """Call a wrapped agent inside a run that records onto `recorder`."""

    async def call() -> None:
        with recording(recorder):
            await wrapped("hi")

    asyncio.run(call())


def _run(
    wrapped: Callable[[str], Awaitable[str]], budget: RunBudget | None = None
) -> tuple[int, int]:
    """Call a wrapped agent inside a run and return the tokens it recorded."""
    recorder = RunRecorder(budget=budget)
    _record(wrapped, recorder)
    return recorder.input_tokens, recorder.output_tokens


def _unmetered(wrapped: Callable[[str], Awaitable[str]]) -> int:
    recorder = RunRecorder()
    _record(wrapped, recorder)
    return recorder.unmetered_calls


def _tight_budget() -> RunBudget:
    return RunBudget(5, 60, CostLimit(max_usd=0.0, input_per_1k=1, output_per_1k=1))


# --- LangGraph, with fake langchain_core modules -------------------------------------


class _Runnable:
    """Stands in for `langchain_core.runnables.Runnable`."""


class _Handler:
    """Stands in for `BaseCallbackHandler`."""


def _llm_result(*usages: dict[str, int] | None) -> Any:
    """One `LLMResult` per call: a batch per usage, each with one generation."""
    batches = [
        [types.SimpleNamespace(message=types.SimpleNamespace(usage_metadata=usage))]
        for usage in usages
    ]
    return types.SimpleNamespace(generations=batches)


class _Graph(_Runnable):
    def __init__(self, *results: Any) -> None:
        self.results = results
        self.finished_calls = 0

    async def ainvoke(self, payload: Any, config: dict[str, Any]) -> Any:
        for result in self.results:
            for handler in config["callbacks"]:
                assert handler.raise_error and handler.run_inline
                handler.on_llm_end(result, run_id="r")
            self.finished_calls += 1
        return {"messages": [types.SimpleNamespace(content="done")]}


@pytest.fixture
def fake_langchain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(
        sys.modules, "langchain_core.callbacks", types.SimpleNamespace(BaseCallbackHandler=_Handler)
    )
    monkeypatch.setitem(
        sys.modules, "langchain_core.runnables", types.SimpleNamespace(Runnable=_Runnable)
    )


@pytest.mark.usefixtures("fake_langchain")
@pytest.mark.parametrize(
    "results, expected",
    [
        (
            [
                _llm_result({"input_tokens": 10, "output_tokens": 2}),
                _llm_result({"input_tokens": 5, "output_tokens": 1}),
            ],
            (15, 3),
        ),
        ([_llm_result(None)], (0, 0)),  # a provider that reports nothing
        ([types.SimpleNamespace(generations=[[]])], (0, 0)),
        ([types.SimpleNamespace(generations=[[types.SimpleNamespace(text="x")]])], (0, 0)),
    ],
)
def test_langgraph_agent_records_usage_of_each_model_call(
    results: list[Any], expected: tuple[int, int]
) -> None:
    assert _run(langgraph_agent(_Graph(*results))) == expected


@pytest.mark.usefixtures("fake_langchain")
def test_langgraph_agent_cost_limit_stops_the_graph_at_that_call() -> None:
    call = _llm_result({"input_tokens": 10, "output_tokens": 2})
    graph = _Graph(call, call)

    with pytest.raises(CostLimitError):
        _run(langgraph_agent(graph), _tight_budget())

    assert graph.finished_calls == 0


@pytest.mark.usefixtures("fake_langchain")
@pytest.mark.parametrize(
    "results, unmetered",
    [
        ([_llm_result({"input_tokens": 10, "output_tokens": 2})], 0),
        ([_llm_result({"input_tokens": 10, "output_tokens": 2}), _llm_result(None)], 1),
        ([_llm_result(None, None)], 2),  # one batch per prompt
        ([types.SimpleNamespace(generations=[[]])], 1),
    ],
)
def test_langgraph_agent_counts_model_calls_without_usage(
    results: list[Any], unmetered: int
) -> None:
    assert _unmetered(langgraph_agent(_Graph(*results))) == unmetered


class _FailingGraph(_Runnable):
    """A graph that survives a failed model call."""

    async def ainvoke(self, payload: Any, config: dict[str, Any]) -> Any:
        for handler in config["callbacks"]:
            handler.on_llm_error(TimeoutError(), run_id="r")
        return {"messages": [types.SimpleNamespace(content="done")]}


@pytest.mark.usefixtures("fake_langchain")
def test_langgraph_agent_counts_a_failed_model_call() -> None:
    assert _unmetered(langgraph_agent(_FailingGraph())) == 1


# --- OpenAI Agents SDK, with a fake `agents` module ----------------------------------


_Context = TypeVar("_Context")


class _RunHooks(Generic[_Context]):
    pass


def _context(input_tokens: int, output_tokens: int) -> Any:
    usage = types.SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens)
    return types.SimpleNamespace(usage=usage)


def _fake_agents(
    monkeypatch: pytest.MonkeyPatch, totals: list[tuple[int, int]], final: tuple[int, int]
) -> list[int]:
    """`totals` is the run's cumulative usage at each `on_llm_end`, `final` at the end."""
    finished: list[int] = []

    class Runner:
        @staticmethod
        async def run(agent: Any, message: str, hooks: Any) -> Any:
            assert _RunHooks in type(hooks).__mro__
            for total in totals:
                await hooks.on_llm_end(_context(*total), agent, object())
                finished.append(1)
            return types.SimpleNamespace(final_output="done", context_wrapper=_context(*final))

    monkeypatch.setitem(
        sys.modules, "agents", types.SimpleNamespace(Runner=Runner, RunHooks=_RunHooks[Any])
    )
    return finished


@pytest.mark.parametrize(
    "totals, final",
    [
        ([(10, 2), (15, 3)], (15, 3)),  # no call is counted twice
        ([(10, 2)], (15, 3)),  # a nested agent's usage appears only in the total
        ([], (15, 3)),
    ],
)
def test_openai_agent_records_the_usage_of_the_whole_run(
    monkeypatch: pytest.MonkeyPatch, totals: list[tuple[int, int]], final: tuple[int, int]
) -> None:
    _fake_agents(monkeypatch, totals, final)

    assert _run(openai_agent("AGENT")) == final


def test_openai_agent_cost_limit_stops_the_run_at_that_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finished = _fake_agents(monkeypatch, [(10, 2), (15, 3)], (15, 3))

    with pytest.raises(CostLimitError):
        _run(openai_agent("AGENT"), _tight_budget())

    assert finished == []


def _response(input_tokens: int = 1, output_tokens: int = 1) -> Any:
    usage = types.SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens)
    return types.SimpleNamespace(usage=usage)


def _scripted_agents(
    monkeypatch: pytest.MonkeyPatch, script: Callable[[Any], Awaitable[None]]
) -> None:
    """A fake SDK whose run drives the hooks with `script`, then answers."""

    class Runner:
        @staticmethod
        async def run(agent: Any, message: str, hooks: Any) -> Any:
            await script(hooks)
            return types.SimpleNamespace(final_output="done")

    monkeypatch.setitem(
        sys.modules, "agents", types.SimpleNamespace(Runner=Runner, RunHooks=_RunHooks[Any])
    )


async def _one_call_then(hooks: Any, total: tuple[int, int], end: BaseException | None) -> None:
    """One metered model call, after which the shared total grows to `total` and `end` is raised."""
    context = _context(10, 2)
    await hooks.on_llm_start(context, "AGENT", None, [])
    await hooks.on_llm_end(context, "AGENT", _response())
    context.usage.input_tokens, context.usage.output_tokens = total  # a nested agent's calls
    if end is not None:
        raise end


@pytest.mark.parametrize("error", [ValueError("boom"), asyncio.CancelledError()])
def test_openai_agent_keeps_the_usage_of_a_run_that_does_not_finish(
    monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    _scripted_agents(monkeypatch, lambda hooks: _one_call_then(hooks, (15, 3), error))
    recorder = RunRecorder()

    with pytest.raises(type(error)):
        _record(openai_agent("AGENT"), recorder)

    assert (recorder.input_tokens, recorder.output_tokens) == (15, 3)
    assert recorder.unmetered_calls == 0


def test_openai_agent_cost_limit_does_not_replace_the_agents_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def script(hooks: Any) -> None:
        await hooks.on_llm_start(_context(10, 2), "AGENT", None, [])
        raise ValueError("boom")

    _scripted_agents(monkeypatch, script)
    recorder = RunRecorder(budget=_tight_budget())

    with pytest.raises(ValueError, match="boom"):
        _record(openai_agent("AGENT"), recorder)

    assert isinstance(recorder.failure, CostLimitError)


def test_openai_agent_counts_a_model_call_that_never_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def script(hooks: Any) -> None:
        await hooks.on_llm_start(_context(0, 0), "AGENT", None, [])
        raise TimeoutError

    _scripted_agents(monkeypatch, script)
    recorder = RunRecorder()

    with pytest.raises(TimeoutError):
        _record(openai_agent("AGENT"), recorder)

    assert recorder.unmetered_calls == 1


@pytest.mark.parametrize(
    "response, unmetered",
    [
        (_response(10, 2), 0),
        (_response(10, 0), 0),
        (_response(0, 0), 1),  # a provider that reports nothing
        (types.SimpleNamespace(), 1),
    ],
)
def test_openai_agent_counts_a_reply_without_usage(
    monkeypatch: pytest.MonkeyPatch, response: Any, unmetered: int
) -> None:
    async def script(hooks: Any) -> None:
        context = _context(10, 2)
        await hooks.on_llm_start(context, "AGENT", None, [])
        await hooks.on_llm_end(context, "AGENT", response)

    _scripted_agents(monkeypatch, script)

    assert _unmetered(openai_agent("AGENT")) == unmetered


# --- the real libraries, with fake models (no network, no key) ------------------------


def _real_graph() -> Any:
    graph_mod = pytest.importorskip("langgraph.graph")
    fakes = pytest.importorskip("langchain_core.language_models.fake_chat_models")
    messages = pytest.importorskip("langchain_core.messages")
    usage = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
    model = fakes.GenericFakeChatModel(
        messages=iter([messages.AIMessage(content="pong", usage_metadata=usage)] * 2)
    )

    async def first(state: Any) -> Any:
        return {"messages": [await model.ainvoke(state["messages"])]}

    def second(state: Any) -> Any:  # a sync node runs on another thread
        return {"messages": [model.invoke(state["messages"])]}

    builder = graph_mod.StateGraph(graph_mod.MessagesState)
    builder.add_node("first", first)
    builder.add_node("second", second)
    builder.add_edge(graph_mod.START, "first")
    builder.add_edge("first", "second")
    builder.add_edge("second", graph_mod.END)
    return builder.compile()


def test_langgraph_agent_real_graph_records_usage() -> None:
    assert _run(langgraph_agent(_real_graph())) == (200, 40)


def test_langgraph_agent_real_graph_raises_the_cost_limit() -> None:
    with pytest.raises(CostLimitError):
        _run(langgraph_agent(_real_graph()), _tight_budget())


@pytest.mark.parametrize("streamed", [False, True])
def test_langgraph_agent_real_model_without_usage_is_unmetered(streamed: bool) -> None:
    runnables = pytest.importorskip("langchain_core.runnables")
    fakes = pytest.importorskip("langchain_core.language_models.fake_chat_models")
    messages = pytest.importorskip("langchain_core.messages")
    model = fakes.GenericFakeChatModel(messages=iter([messages.AIMessage(content="a b")]))

    def node(state: Any, config: Any) -> Any:
        if streamed:
            return {"messages": list(model.stream("hi", config=config))}
        return {"messages": [model.invoke("hi", config=config)]}

    assert _unmetered(langgraph_agent(runnables.RunnableLambda(node))) == 1


def test_langgraph_agent_real_model_that_fails_is_unmetered() -> None:
    runnables = pytest.importorskip("langchain_core.runnables")
    fakes = pytest.importorskip("langchain_core.language_models.fake_chat_models")
    messages = pytest.importorskip("langchain_core.messages")

    def fail() -> Any:
        raise ValueError("maybe billed")
        yield

    model = fakes.GenericFakeChatModel(messages=fail())

    def node(state: Any, config: Any) -> Any:
        with contextlib.suppress(ValueError):
            model.invoke("hi", config=config)
        return {"messages": [messages.AIMessage(content="gave up")]}

    assert _unmetered(langgraph_agent(runnables.RunnableLambda(node))) == 1


def _real_agent(*, helper_error: bool = False, main_error: bool = False) -> Any:
    """An agent whose model calls a second agent as a tool, then answers.

    `helper_error` makes the nested agent fail on its second model call, ending
    the run; `main_error` makes the outer agent fail after the nested one finished.
    """
    agents = pytest.importorskip("agents")
    responses = pytest.importorskip("openai.types.responses")

    def text(value: str) -> Any:
        part = responses.ResponseOutputText(type="output_text", text=value, annotations=[])
        return responses.ResponseOutputMessage(
            id="m", type="message", role="assistant", status="completed", content=[part]
        )

    class Model(agents.Model):  # type: ignore[misc, name-defined]
        def __init__(self, *outputs: Any) -> None:
            self.outputs = list(outputs)

        async def get_response(self, *args: Any, **kwargs: Any) -> Any:
            output = self.outputs.pop(0)
            if isinstance(output, Exception):
                raise output
            usage = agents.Usage(requests=1, input_tokens=100, output_tokens=20, total_tokens=120)
            return agents.ModelResponse(output=[output], usage=usage, response_id=None)

        def stream_response(self, *args: Any, **kwargs: Any) -> Any:
            raise NotImplementedError

    agents.set_tracing_disabled(True)  # tracing would try to reach the network

    def noop() -> str:
        """Do nothing."""
        return "ok"

    def tool_call(name: str, arguments: str) -> Any:
        return responses.ResponseFunctionToolCall(
            type="function_call", call_id=name, name=name, arguments=arguments
        )

    helper_outputs: tuple[Any, ...] = (text("help"),)
    tool_options: dict[str, Any] = {}
    if helper_error:
        helper_outputs = (tool_call("noop", "{}"), RuntimeError("nested"))
        tool_options = {"failure_error_function": None}  # let the failure end the run
    helper = agents.Agent(
        name="helper", model=Model(*helper_outputs), tools=[agents.function_tool(noop)]
    )
    tool = helper.as_tool(tool_name="ask_helper", tool_description="Ask.", **tool_options)
    last = RuntimeError("outer") if main_error else text("done")
    call = tool_call("ask_helper", '{"input": "x"}')
    return agents.Agent(name="main", model=Model(call, last), tools=[tool])


def test_openai_agent_real_sdk_records_usage_including_nested_agents() -> None:
    assert _run(openai_agent(_real_agent())) == (300, 60)


def test_openai_agent_real_sdk_raises_the_cost_limit() -> None:
    with pytest.raises(CostLimitError):
        _run(openai_agent(_real_agent()), _tight_budget())


@pytest.mark.parametrize(
    "failure, tokens, unmetered",
    [
        # one outer and one nested call finished; the nested failure is not the outer's call
        ({"helper_error": True}, (200, 40), 0),
        # outer and nested finished, then the outer's second call failed
        ({"main_error": True}, (200, 40), 1),
    ],
)
def test_openai_agent_real_sdk_keeps_usage_of_a_failed_run(
    failure: dict[str, bool], tokens: tuple[int, int], unmetered: int
) -> None:
    recorder = RunRecorder()

    with pytest.raises(Exception, match="nested|outer"):
        _record(openai_agent(_real_agent(**failure)), recorder)

    assert (recorder.input_tokens, recorder.output_tokens) == tokens
    assert recorder.unmetered_calls == unmetered
