"""The common trace every adapter returns (VL-25).

A trace is the ordered record of one run: messages, tool calls with their
results or errors, token usage and timings. Models are frozen so a trace
cannot change after an adapter hands it over, and they serialise to JSON and
YAML without loss. Core only: this module imports nothing from adapters,
services or the CLI.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self

from pydantic import ConfigDict, Field, model_validator

from covenant.core.schema_base import CovenantModel


class TraceModel(CovenantModel):
    """Strict base for trace records; instances are immutable."""

    model_config = ConfigDict(frozen=True)


class TraceError(TraceModel):
    """A failure recorded during a run, e.g. a tool raising or a timeout."""

    kind: str = Field(min_length=1)
    message: str


class Usage(TraceModel):
    """Token counts and wall-clock time for a run. All values are >= 0."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    seconds: float = Field(default=0.0, ge=0)


class MessageStep(TraceModel):
    """A message from the user or the agent."""

    type: Literal["message"] = "message"
    step: int = Field(gt=0)
    role: Literal["user", "assistant"]
    content: str
    seconds: float | None = Field(default=None, ge=0)


class ToolCallStep(TraceModel):
    """One tool call. It ends with a result or an error, never both."""

    type: Literal["tool_call"] = "tool_call"
    step: int = Field(gt=0)
    tool: str = Field(min_length=1)
    args: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    error: TraceError | None = None
    mocked: bool = False
    seconds: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _result_or_error(self) -> Self:
        if self.error is not None and self.result is not None:
            raise ValueError("A tool call has a result or an error, not both.")
        return self


TraceStep = Annotated[MessageStep | ToolCallStep, Field(discriminator="type")]


class Trace(TraceModel):
    """Everything one run did. An empty trace is valid (no messages, no calls)."""

    steps: list[TraceStep] = Field(default_factory=list)
    errors: list[TraceError] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)

    @model_validator(mode="after")
    def _steps_ascend(self) -> Self:
        numbers = [s.step for s in self.steps]
        if any(b <= a for a, b in zip(numbers, numbers[1:], strict=False)):
            raise ValueError("Step numbers must strictly increase.")
        return self
