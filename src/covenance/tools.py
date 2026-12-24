"""The `@tool` decorator agents use to declare their tools (VL-26, VL-30).

    from covenance import tool

    @tool(changes_state=True, name="payments.charge")
    def charge(amount: int) -> dict: ...

Inside a Covenance run each call is recorded (name, arguments, result or error,
duration). In mocked mode the case's mock answers and the real function is
never called. Outside a run the function just runs. `changes_state` has no
default on purpose, matching `tools:` in `vow.yaml`; a bare `@tool` is an error.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from typing import Any, TypeVar, cast

from covenance.adapters.recording import ToolInfo, current_recorder, declare_tool

F = TypeVar("F", bound=Callable[..., Any])

_ATTRIBUTE = "__covenance_tool__"


def tool_info(function: Callable[..., Any]) -> ToolInfo | None:
    """The `@tool` declaration on `function`, or None if it is not a tool."""
    info = getattr(function, _ATTRIBUTE, None)
    return info if isinstance(info, ToolInfo) else None


def tool(*, changes_state: bool, name: str | None = None) -> Callable[[F], F]:
    """Declare a function as an agent tool; `name` defaults to the function name.

    Use the dotted name your `vow.yaml` and case mocks use, e.g. `payments.charge`.
    """
    if not isinstance(changes_state, bool):
        raise TypeError("`changes_state` must be True or False.")
    if name is not None and not name:
        raise ValueError("`name` must not be empty.")

    def decorate(function: F) -> F:
        info = ToolInfo(name or function.__name__, changes_state)
        declare_tool(info)
        signature = inspect.signature(function)

        def bind(args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            return dict(bound.arguments)

        wrapper: Callable[..., Any]
        if inspect.iscoroutinefunction(function):

            @functools.wraps(function)
            async def wrapper(*args: Any, **kwargs: Any) -> Any:
                recorder = current_recorder()
                if recorder is None:
                    return await function(*args, **kwargs)
                call_args = bind(args, kwargs)
                started = recorder.clock()
                outcome = recorder.mock_outcome(info.name)
                if outcome is not None:
                    if outcome.delay:
                        await recorder.async_sleep(outcome.delay)
                    return recorder.settle_mock(info.name, call_args, started, outcome)
                try:
                    result = await function(*args, **kwargs)
                except Exception as exc:
                    recorder.record_real(info.name, call_args, started, exc=exc)
                    raise
                recorder.record_real(info.name, call_args, started, result=result)
                return result

        else:

            @functools.wraps(function)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                recorder = current_recorder()
                if recorder is None:
                    return function(*args, **kwargs)
                call_args = bind(args, kwargs)
                started = recorder.clock()
                outcome = recorder.mock_outcome(info.name)
                if outcome is not None:
                    if outcome.delay:
                        recorder.sleep(outcome.delay)
                    return recorder.settle_mock(info.name, call_args, started, outcome)
                try:
                    result = function(*args, **kwargs)
                except Exception as exc:
                    recorder.record_real(info.name, call_args, started, exc=exc)
                    raise
                recorder.record_real(info.name, call_args, started, result=result)
                return result

        setattr(wrapper, _ATTRIBUTE, info)
        return cast(F, wrapper)

    return decorate
