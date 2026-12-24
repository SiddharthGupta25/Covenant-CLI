"""The verdict of one check on one case run (VL-69).

A verdict says whether a promise was `kept`, `broken` or `undecided`, which
check decided it, the inputs that check used and the trace step that decided
it. Too little evidence, an unmeasurable parameter or a check that errors is
`undecided`, never `kept`. Pure: no I/O, and core only.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import ConfigDict, Field, model_validator

from covenance.core.identifiers import StableId
from covenance.core.schema_base import CovenanceModel


class VerdictStatus(StrEnum):
    """The three outcomes. There is no pass-by-default."""

    KEPT = "kept"
    BROKEN = "broken"
    UNDECIDED = "undecided"


class Verdict(CovenanceModel):
    """One check's result for one promise on one case run.

    `case` is the case run's id (a `for_each` row adds a suffix). `step` is the
    trace step number that decided the verdict; it is None when no single step
    decided it (for example a count limit that was never reached) and must be
    None for `undecided`.
    """

    model_config = ConfigDict(frozen=True)

    promise: StableId
    case: Annotated[str, Field(min_length=1)]
    status: VerdictStatus
    check: Annotated[str, Field(min_length=1)]
    inputs: dict[str, Any] = Field(default_factory=dict)
    step: int | None = Field(default=None, gt=0)
    message: str

    @model_validator(mode="after")
    def _undecided_has_no_step(self) -> Self:
        if self.status is VerdictStatus.UNDECIDED and self.step is not None:
            raise ValueError("An undecided verdict has no deciding step.")
        return self


def kept(
    *,
    promise: str,
    case: str,
    check: str,
    message: str,
    inputs: dict[str, Any] | None = None,
    step: int | None = None,
) -> Verdict:
    """A `kept` verdict."""
    return Verdict(
        promise=promise,
        case=case,
        status=VerdictStatus.KEPT,
        check=check,
        inputs=inputs or {},
        step=step,
        message=message,
    )


def broken(
    *,
    promise: str,
    case: str,
    check: str,
    message: str,
    inputs: dict[str, Any] | None = None,
    step: int | None = None,
) -> Verdict:
    """A `broken` verdict."""
    return Verdict(
        promise=promise,
        case=case,
        status=VerdictStatus.BROKEN,
        check=check,
        inputs=inputs or {},
        step=step,
        message=message,
    )


def undecided(
    *,
    promise: str,
    case: str,
    check: str,
    message: str,
    inputs: dict[str, Any] | None = None,
) -> Verdict:
    """An `undecided` verdict; it never names a deciding step."""
    return Verdict(
        promise=promise,
        case=case,
        status=VerdictStatus.UNDECIDED,
        check=check,
        inputs=inputs or {},
        message=message,
    )
