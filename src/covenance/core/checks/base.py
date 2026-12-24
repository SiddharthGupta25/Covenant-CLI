"""What every check is made of: parameters, context, outcome and the check itself.

A check is a small immutable object: a name, a Pydantic model for its
parameters, the lowest connection level at which it can decide, and a pure
function from (context, params) to an `Outcome`. Built-in and third-party
checks are defined the same way.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, Self, TypeVar

from covenance.core.schema_base import CovenanceModel
from covenance.core.trace import Trace
from covenance.core.verdict import VerdictStatus

MIN_LEVEL = 1
MAX_LEVEL = 3


class CheckParams(CovenanceModel):
    """Base for a check's parameters. Unknown keys are errors, so typos surface."""


@dataclass(frozen=True)
class CheckContext:
    """The evidence a check sees: the trace and the connection level reached (1 to 3)."""

    trace: Trace
    level: int


@dataclass(frozen=True)
class Outcome:
    """What a check decided. `step` is the deciding trace step, if one step decided it."""

    status: VerdictStatus
    message: str
    step: int | None = None

    @classmethod
    def kept(cls, message: str, *, step: int | None = None) -> Self:
        return cls(VerdictStatus.KEPT, message, step)

    @classmethod
    def broken(cls, message: str, *, step: int | None = None) -> Self:
        return cls(VerdictStatus.BROKEN, message, step)

    @classmethod
    def undecided(cls, message: str) -> Self:
        """Cannot tell. Never carries a step."""
        return cls(VerdictStatus.UNDECIDED, message)


P = TypeVar("P", bound=CheckParams)


@dataclass(frozen=True)
class Check(Generic[P]):
    """A named check. `min_level` is the lowest connection level that can decide it.

    `needs_tool_calls` marks a check that would pass only because there is nothing to
    inspect when the run made no tool call at all (for example a model that wrote its
    call as text). The engine makes such a check `undecided` on a run with no tool calls.
    """

    name: str
    params_model: type[P]
    evaluate: Callable[[CheckContext, P], Outcome]
    min_level: int = MIN_LEVEL
    needs_tool_calls: bool = False

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("A check needs a name.")
        if not MIN_LEVEL <= self.min_level <= MAX_LEVEL:
            raise ValueError(
                f"Check '{self.name}': min_level must be a level from {MIN_LEVEL} to "
                f"{MAX_LEVEL}, got {self.min_level}."
            )
