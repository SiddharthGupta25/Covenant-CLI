"""Schema for case files: one situation to put the agent in (VL-18).

A case gives the input (a single `input` or a list of `turns`), the promises
it tests, tool mocks and expected values. Whether the promise IDs in `tests`
exist is a cross-file check done by `vow draft lint`, not here. Running
multi-turn cases is S4; this schema only describes them.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self

from pydantic import Discriminator, Field, Tag, field_validator, model_validator
from pydantic_core import PydanticCustomError

from covenance.core.identifiers import StableId
from covenance.core.schema_base import CovenanceModel

NonEmptyStr = Annotated[str, Field(min_length=1)]


class Turn(CovenanceModel):
    """One message from the user."""

    user: NonEmptyStr


class _Outcome(CovenanceModel):
    """A `result` or an `error`; subclasses decide which combinations are legal."""

    result: Any = None
    error: NonEmptyStr | None = None
    delay: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    """Seconds to wait before the outcome is returned; a modifier, not an outcome."""

    @property
    def has_result(self) -> bool:
        """True when `result` was written, even if its value is null or empty."""
        return "result" in self.model_fields_set


class MockStep(_Outcome):
    """One canned tool outcome: a result or an error, never both."""

    @model_validator(mode="after")
    def _one_outcome(self) -> Self:
        if self.has_result == (self.error is not None):
            raise ValueError("A mock step needs exactly one of `result` or `error`.")
        return self


class ToolMock(_Outcome):
    """A mocked tool: one outcome, or a `sequence` of outcomes, one per call."""

    sequence: Annotated[list[MockStep], Field(min_length=1)] | None = None

    @model_validator(mode="after")
    def _one_form(self) -> Self:
        given = int(self.has_result) + int(self.error is not None) + int(self.sequence is not None)
        if given != 1:
            raise ValueError("A mock needs exactly one of `result`, `error` or `sequence`.")
        if self.sequence is not None and self.delay is not None:
            raise ValueError("Put `delay` on each sequence step, not next to `sequence`.")
        return self


LIVE = "live"
"""The one string a mock may be: run the real tool instead of a canned outcome."""


def _mock_kind(value: Any) -> str:
    """Pick the union branch so a bad string is reported against `live`, not `ToolMock`."""
    return LIVE if isinstance(value, str) else "mock"


MockSpec = Annotated[
    Annotated[Literal["live"], Tag(LIVE)] | Annotated[ToolMock, Tag("mock")],
    Discriminator(_mock_kind),
]
"""A case's entry for one tool: canned outcomes, or `live` to call the real function."""


class Expectations(CovenanceModel):
    """Expected values after the run."""

    end_state: dict[str, Any] = Field(default_factory=dict)


class Case(CovenanceModel):
    """The whole case file."""

    version: int
    id: StableId
    tags: list[NonEmptyStr] = Field(default_factory=list)
    tests: Annotated[list[StableId], Field(min_length=1)]
    for_each: NonEmptyStr | None = None
    input: NonEmptyStr | None = None
    turns: Annotated[list[Turn], Field(min_length=1)] = Field(default_factory=list)
    mocks: dict[str, MockSpec] = Field(default_factory=dict)
    expect: Expectations = Field(default_factory=Expectations)

    @field_validator("tests")
    @classmethod
    def _unique_tests(cls, tests: list[str]) -> list[str]:
        if len(set(tests)) != len(tests):
            raise PydanticCustomError(
                "duplicate_tests",
                "`tests` lists the same promise more than once.",
                {"fix": "List each promise id once."},
            )
        return tests

    @model_validator(mode="after")
    def _input_form(self) -> Self:
        has_input = self.input is not None
        has_turns = bool(self.turns)
        if has_input == has_turns:
            raise PydanticCustomError(
                "input_form",
                "A case needs exactly one of `input` and `turns`.",
                {"fix": "Use `input` for one message, or `turns` for a conversation."},
            )
        if self.for_each is not None and not has_input:
            raise PydanticCustomError(
                "for_each_input",
                "`for_each` needs an `input` template.",
                {"fix": "Add `input` with {placeholders}, or remove `for_each`."},
            )
        return self
