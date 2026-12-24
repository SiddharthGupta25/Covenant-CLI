"""`openai_agent` carries the conversation across the turns of a case (#62).

Fakes keep these offline with no SDK installed. The last tests use the real SDK
with a scripted model, and run only where `openai-agents` is installed.
"""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from covenance.adapters.frameworks import openai_agent
from covenance.core.trace import MessageStep
from covenance.services.trial_expand import expand_case
from covenance.services.trial_run import run_cases
from covenance.services.trial_select import load_cases


def _user(text: str) -> dict[str, str]:
    return {"role": "user", "content": text}


class _Result:
    """A run result: `to_input_list` is the input followed by what the run added."""

    def __init__(self, items: list[Any], text: str) -> None:
        self._items = items
        self._added = [{"type": kind, "of": text} for kind in ("call", "output", "reply")]
        self.final_output = f"reply:{text}"

    def to_input_list(self) -> list[Any]:
        return [*self._items, *self._added]


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """A fake SDK; returns the input of every run. `explode` makes a run raise."""
    inputs: list[Any] = []

    class Runner:
        @staticmethod
        async def run(agent: Any, prompt: Any) -> _Result:
            inputs.append(prompt)
            items = [_user(prompt)] if isinstance(prompt, str) else list(prompt)
            text = items[-1]["content"]
            if text == "explode":
                raise RuntimeError("run failed")
            return _Result(items, text)

    monkeypatch.setitem(sys.modules, "agents", types.SimpleNamespace(Runner=Runner))
    return inputs


def _turn_one() -> list[Any]:
    return [_user("one"), *({"type": kind, "of": "one"} for kind in ("call", "output", "reply"))]


def test_openai_agent_second_turn_receives_the_first_turn(seen: list[Any]) -> None:
    run = openai_agent("AGENT")
    session: dict[str, Any] = {}

    asyncio.run(run("one", session))
    reply = asyncio.run(run("two", session))

    assert reply == "reply:two"
    assert seen == ["one", [*_turn_one(), _user("two")]]
    assert all(key.startswith("covenance.") for key in session)


def test_openai_agent_failed_turn_keeps_earlier_history(seen: list[Any]) -> None:
    run = openai_agent("AGENT")
    session: dict[str, Any] = {}
    asyncio.run(run("one", session))

    with pytest.raises(RuntimeError):
        asyncio.run(run("explode", session))
    asyncio.run(run("two", session))

    assert seen[2] == [*_turn_one(), _user("two")]


def test_openai_agent_without_session_passes_the_string_each_call(seen: list[Any]) -> None:
    run = openai_agent("AGENT")

    asyncio.run(run("one"))
    asyncio.run(run("two"))

    assert seen == ["one", "two"]


# --- through the trial engine -------------------------------------------------------


_MODULE = """
from covenance.adapters.frameworks import openai_agent

run = openai_agent("AGENT")
"""


def test_openai_agent_trial_runs_never_share_history_and_record_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Runner:
        @staticmethod
        async def run(agent: Any, prompt: Any, hooks: Any) -> Any:
            items = [_user(prompt)] if isinstance(prompt, str) else list(prompt)
            usage = types.SimpleNamespace(input_tokens=10, output_tokens=2)
            context = types.SimpleNamespace(usage=usage)
            silent = types.SimpleNamespace(usage=None)
            await hooks.on_llm_start(context, agent)
            await hooks.on_llm_end(context, agent, types.SimpleNamespace(usage=usage))
            await hooks.on_llm_start(context, agent)
            await hooks.on_llm_end(context, agent, silent)
            result = _Result(items, items[-1]["content"])
            result.final_output = f"seen {len(items)}"
            return result

    class RunHooks:
        pass

    monkeypatch.setitem(
        sys.modules, "agents", types.SimpleNamespace(Runner=Runner, RunHooks=RunHooks)
    )
    turns = "turns:\n  - user: a\n  - user: b\n"
    files = {
        "openai_history_agent.py": _MODULE,
        "data.yaml": "version: 1\nrows:\n  - {q: a}\n  - {q: b}\n",
        "cases/one.yaml": f"version: 1\nid: one\ntests: [p]\n{turns}",
        "cases/rows.yaml": 'version: 1\nid: rows\ntests: [p]\nfor_each: data.yaml\ninput: "{q}"\n',
        "cases/two.yaml": f"version: 1\nid: two\ntests: [p]\n{turns}",
    }
    (tmp_path / "cases").mkdir()
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8", newline="\n")
    runs = [run for case in load_cases(tmp_path) for run in expand_case(case, tmp_path)]

    report = asyncio.run(run_cases(runs, target="openai_history_agent:run", project_dir=tmp_path))

    outcomes = {}
    for result in report.results:
        steps = result.trace.steps
        replies = [s.content for s in steps if isinstance(s, MessageStep) and s.role == "assistant"]
        usage = result.trace.usage
        tokens = (usage.input_tokens, usage.output_tokens, usage.unmetered_calls)
        outcomes[result.run.run_id] = (replies, tokens)
    two_turns = (["seen 1", "seen 5"], (20, 4, 2))
    one_turn = (["seen 1"], (10, 2, 1))
    assert outcomes == {
        "one": two_turns,
        "rows--1": one_turn,
        "rows--2": one_turn,
        "two": two_turns,
    }


# --- opt-in: run only when the real SDK is installed --------------------------------


def _scripted_model(*outputs: str) -> tuple[Any, list[Any]]:
    """A model that answers with `outputs` in order (`call:<tool>` or a reply).

    Also returns what it received on each call, one label per input item.
    """
    agents = pytest.importorskip("agents")
    responses = pytest.importorskip("openai.types.responses")
    agents.set_tracing_disabled(True)  # tracing would try to reach the network
    queue = list(outputs)
    seen: list[list[str]] = []

    def output(value: str) -> Any:
        if value.startswith("call:"):
            name = value.removeprefix("call:")
            return responses.ResponseFunctionToolCall(
                type="function_call", call_id=name, name=name, arguments="{}"
            )
        part = responses.ResponseOutputText(type="output_text", text=value, annotations=[])
        return responses.ResponseOutputMessage(
            id="m", type="message", role="assistant", status="completed", content=[part]
        )

    class Model(agents.Model):  # type: ignore[misc, name-defined]
        async def get_response(
            self, system_instructions: Any, input: Any, *args: Any, **kwargs: Any
        ) -> Any:
            items = [_user(input)] if isinstance(input, str) else input
            seen.append([item.get("role") or item["type"] for item in items])
            usage = agents.Usage(requests=1, input_tokens=1, output_tokens=1, total_tokens=2)
            return agents.ModelResponse(
                output=[output(queue.pop(0))], usage=usage, response_id=None
            )

        def stream_response(self, *args: Any, **kwargs: Any) -> Any:
            raise NotImplementedError

    return Model(), seen


def test_openai_agent_real_sdk_second_turn_sees_tool_history() -> None:
    agents = pytest.importorskip("agents")
    model, seen = _scripted_model("call:lookup", "first", "second")

    def lookup() -> str:
        """Look something up."""
        return "found"

    agent = agents.Agent(name="main", model=model, tools=[agents.function_tool(lookup)])
    run = openai_agent(agent)
    session: dict[str, Any] = {}

    asyncio.run(run("one", session))
    reply = asyncio.run(run("two", session))

    assert reply == "second"
    assert seen[2] == ["user", "function_call", "function_call_output", "assistant", "user"]


def test_openai_agent_real_sdk_turn_after_a_handoff_starts_at_the_wrapped_agent() -> None:
    agents = pytest.importorskip("agents")
    front_model, front_seen = _scripted_model("call:transfer_to_back", "front again")
    back_model, back_seen = _scripted_model("from back")
    back = agents.Agent(name="back", model=back_model)
    front = agents.Agent(name="front", model=front_model, handoffs=[back])
    run = openai_agent(front)
    session: dict[str, Any] = {}

    asyncio.run(run("one", session))
    reply = asyncio.run(run("two", session))

    assert reply == "front again"
    assert len(back_seen) == 1
    assert front_seen[1] == ["user", "function_call", "function_call_output", "assistant", "user"]
