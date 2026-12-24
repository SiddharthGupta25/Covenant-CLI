"""`@check`: write a check as one function instead of a model, a function and a `Check`.

The first argument says what the function judges: `reply` (the agent's last
reply, a `str`) or `trace` (the whole run). Every other argument is a parameter
the charter gives, validated against its annotation. The function returns
`True` (kept), `False` (broken), `None` (undecided) or `kept(...)`,
`broken(...)` or `undecided(...)` to say why. Anything else is `undecided`, so
a sloppy return is never a pass.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import replace
from typing import Any, get_type_hints, overload

from pydantic import Field, create_model

from covenance.core.checks.base import Check, CheckContext, CheckParams, Outcome
from covenance.core.trace import MessageStep
from covenance.core.verdict import VerdictStatus

LOCAL_PREFIX = "local."
# A rule about the whole run is usually about tools, and an agent that records
# none would otherwise look as if it never called one.
_DEFAULT_LEVELS = {"reply": 1, "trace": 2}

CheckFunction = Callable[..., object]


def kept(message: str, *, step: int | None = None) -> Outcome:
    """The promise held, and why. `step` is the trace step that decided it."""
    return Outcome.kept(message, step=step)


def broken(message: str, *, step: int | None = None) -> Outcome:
    """The promise was broken, and why. `step` is the trace step that decided it."""
    return Outcome.broken(message, step=step)


def undecided(message: str) -> Outcome:
    """The evidence cannot settle it, and why."""
    return Outcome.undecided(message)


@overload
def check(function: CheckFunction) -> Check[CheckParams]: ...


@overload
def check(
    *, name: str | None = None, min_level: int | None = None
) -> Callable[[CheckFunction], Check[CheckParams]]: ...


def check(
    function: CheckFunction | None = None,
    *,
    name: str | None = None,
    min_level: int | None = None,
) -> Check[CheckParams] | Callable[[CheckFunction], Check[CheckParams]]:
    """Turn a function into a `Check`.

    `name` defaults to `local.<function name>`. `min_level` defaults to 1 for a
    `reply` check and 2 for a `trace` check. For `reply` checks the reply's step
    is recorded as the deciding step, and a run with no reply is `undecided`
    without calling the function.

    Raises `TypeError` for a function that cannot be a check.
    """
    if function is None:
        return lambda f: _build(f, name, min_level)
    return _build(function, name, min_level)


def _build(function: CheckFunction, name: str | None, min_level: int | None) -> Check[CheckParams]:
    label = f"check `{function.__name__}`"
    if inspect.iscoroutinefunction(function):
        raise TypeError(f"{label}: an async function cannot be a check")
    parameters = list(inspect.signature(function).parameters.values())
    if not parameters or parameters[0].name not in _DEFAULT_LEVELS:
        raise TypeError(f"{label}: the first argument must be `reply` or `trace`")
    subject, arguments = parameters[0].name, parameters[1:]

    hints = get_type_hints(function, include_extras=True)
    fields: dict[str, Any] = {}
    names: dict[str, str] = {}
    for index, argument in enumerate(arguments):
        if argument.kind not in (argument.POSITIONAL_OR_KEYWORD, argument.KEYWORD_ONLY):
            raise TypeError(f"{label}: `{argument.name}` must be a plain named argument")
        if argument.name == "type":
            raise TypeError(f"{label}: `type` names the check in the charter; rename it")
        if argument.name not in hints:
            raise TypeError(f"{label}: `{argument.name}` needs a type, such as `int`")
        default = ... if argument.default is argument.empty else argument.default
        # An alias keeps names such as `schema` from clashing with the model's own.
        field = f"field_{index}"
        names[field] = argument.name
        fields[field] = (hints[argument.name], Field(default, alias=argument.name))
    params_model = create_model(function.__name__, __base__=CheckParams, **fields)
    check_name = name if name is not None else f"{LOCAL_PREFIX}{function.__name__}"

    def evaluate(context: CheckContext, params: CheckParams) -> Outcome:
        given = {argument: getattr(params, field) for field, argument in names.items()}
        if subject == "trace":
            return _outcome(check_name, function(context.trace, **given))
        for step in reversed(context.trace.steps):
            if isinstance(step, MessageStep) and step.role == "assistant":
                outcome = _outcome(check_name, function(step.content, **given))
                if outcome.status is not VerdictStatus.UNDECIDED and outcome.step is None:
                    return replace(outcome, step=step.step)
                return outcome
        return Outcome.undecided("No evidence: the agent gave no reply.")

    level = min_level if min_level is not None else _DEFAULT_LEVELS[subject]
    return Check(check_name, params_model, evaluate, min_level=level)


def _outcome(name: str, result: object) -> Outcome:
    """What the function's return value means. Only a real `True` is kept."""
    if isinstance(result, Outcome):
        return result
    if result is True:
        return Outcome.kept(f"{name} returned True.")
    if result is False:
        return Outcome.broken(f"{name} returned False.")
    if result is None:
        return Outcome.undecided(f"{name} returned None.")
    # The value is not quoted: it may be the reply or an argument.
    return Outcome.undecided(
        f"{name} returned a {type(result).__name__}, expected True, False or None."
    )
