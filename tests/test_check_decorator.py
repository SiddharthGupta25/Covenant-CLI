"""`@check`: a project check written as one function."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from covenance import ToolCallStep, Trace, broken, check, kept, undecided
from covenance.core.charter_schema import Promise
from covenance.core.checks.base import Check
from covenance.core.checks.builtin import builtin_registry
from covenance.core.checks.engine import evaluate_promise
from covenance.core.trace import MessageStep
from covenance.core.verdict import Verdict, VerdictStatus
from covenance.services.project_checks import add_project_checks

_REPLY = Trace(steps=[MessageStep(step=1, role="assistant", content="hello")])


def _judge(made: Check[Any], trace: Trace = _REPLY, level: int = 3, **params: Any) -> Verdict:
    registry = builtin_registry()
    registry.register(made)
    promise = Promise.model_validate(
        {"id": "p", "kind": "must", "text": "t", "check": {"type": made.name, **params}}
    )
    return evaluate_promise(promise, case="c", trace=trace, level=level, registry=registry)


@check
def short_reply(reply: str, limit: int, schema: str = "any") -> object:
    if len(reply) <= limit:
        return True
    return broken(f"reply is {len(reply)} characters, limit is {limit}")


def test_check_reply_function_takes_its_name_params_and_step_from_the_signature() -> None:
    verdict = _judge(short_reply, limit=10)

    assert short_reply.name == "local.short_reply"
    assert short_reply.min_level == 1
    assert verdict.status is VerdictStatus.KEPT
    assert verdict.inputs == {"limit": 10, "schema": "any"}
    assert verdict.step == 1


def test_check_custom_message_is_kept_on_the_verdict() -> None:
    verdict = _judge(short_reply, limit=2)

    assert verdict.status is VerdictStatus.BROKEN
    assert verdict.message == "reply is 5 characters, limit is 2"
    assert verdict.step == 1


@pytest.mark.parametrize(
    ("params", "problem"),
    [({}, "limit"), ({"limit": "lots"}, "limit"), ({"limit": 1, "extra": 1}, "extra")],
)
def test_check_bad_params_are_undecided(params: dict[str, Any], problem: str) -> None:
    verdict = _judge(short_reply, **params)

    assert verdict.status is VerdictStatus.UNDECIDED
    assert problem in verdict.message


@pytest.mark.parametrize(
    ("result", "status"),
    [
        (True, VerdictStatus.KEPT),
        (False, VerdictStatus.BROKEN),
        (None, VerdictStatus.UNDECIDED),
        (1, VerdictStatus.UNDECIDED),
        ("yes", VerdictStatus.UNDECIDED),
        (kept("fine"), VerdictStatus.KEPT),
        (undecided("cannot tell"), VerdictStatus.UNDECIDED),
    ],
)
def test_check_return_value_decides_and_only_true_passes(
    result: object, status: VerdictStatus
) -> None:
    @check
    def returns(reply: str) -> object:
        return result

    assert _judge(returns).status is status


def test_check_reply_function_without_a_reply_is_undecided_and_not_called() -> None:
    @check
    def never(reply: str) -> object:
        raise AssertionError("must not be called")

    trace = Trace(steps=[MessageStep(step=1, role="user", content="hi")])

    assert "no reply" in _judge(never, trace).message


@pytest.mark.parametrize(
    ("level", "status"), [(1, VerdictStatus.UNDECIDED), (2, VerdictStatus.BROKEN)]
)
def test_check_trace_function_needs_level_2(level: int, status: VerdictStatus) -> None:
    @check
    def no_refunds(trace: Trace) -> object:
        for step in trace.steps:
            if isinstance(step, ToolCallStep) and step.tool == "refund":
                return broken("a refund was issued", step=step.step)
        return True

    trace = Trace(steps=[ToolCallStep(step=4, tool="refund")])

    assert _judge(no_refunds, trace, level).status is status


def test_check_options_override_name_and_level() -> None:
    @check(name="acme.any", min_level=1)
    def anything(trace: Trace) -> object:
        return True

    assert (anything.name, anything.min_level) == ("acme.any", 1)


async def _async(reply: str) -> bool:
    return True


def _no_subject(limit: int) -> bool:
    return True


def _untyped(reply: str, limit) -> bool:  # type: ignore[no-untyped-def]
    return True


def _star(reply: str, *args: int) -> bool:
    return True


def _type(reply: str, type: str) -> bool:
    return True


@pytest.mark.parametrize(
    ("function", "reason"),
    [
        (_async, "async"),
        (_no_subject, "`reply` or `trace`"),
        (_untyped, "needs a type"),
        (_star, "plain named argument"),
        (_type, "rename it"),
    ],
)
def test_check_unusable_function_is_rejected(function: Callable[..., object], reason: str) -> None:
    with pytest.raises(TypeError, match=reason):
        check(function)


def test_add_project_checks_loads_a_decorated_function(tmp_path: Path) -> None:
    (tmp_path / "decorated.py").write_text(
        "from __future__ import annotations\n"
        "from covenance import check\n"
        "@check\n"
        "def short(reply: str, limit: int):\n"
        "    return len(reply) <= limit\n",
        encoding="utf-8",
    )
    registry = builtin_registry()

    assert add_project_checks(registry, {"local.short": "decorated:short"}, tmp_path) == ()
    made = registry.get("local.short")
    assert made is not None
    assert made.params_model.model_validate({"limit": 3}).model_dump(by_alias=True) == {"limit": 3}
