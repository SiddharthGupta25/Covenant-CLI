"""The common trace every adapter returns (VL-25).

A trace is the ordered record of one run: messages, tool calls with their
results or errors, token usage and timings. Models are frozen so a trace
cannot change after an adapter hands it over, and they serialise to JSON and
YAML without loss. Core only: this module imports nothing from adapters,
services or the CLI.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from covenance.core.schema_base import CovenanceModel


class TraceModel(CovenanceModel):
    """Strict base for trace records; instances are immutable."""

    model_config = ConfigDict(frozen=True)


class TraceError(TraceModel):
    """A failure recorded during a run, e.g. a tool raising or a timeout.

    `turn` (counted from 1) says which user message of a multi-turn
    conversation it happened on; None when the source does not know.
    """

    kind: str = Field(min_length=1)
    message: str
    turn: int | None = Field(default=None, gt=0)


class Usage(TraceModel):
    """Token counts and wall-clock time for a run. All values are >= 0.

    `unmetered_calls` counts model calls known to have run without reporting
    their tokens; above 0 the token counts are only a lower bound.
    """

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    seconds: float = Field(default=0.0, ge=0)
    unmetered_calls: int = Field(default=0, ge=0)


class MessageStep(TraceModel):
    """A message from the user or the agent."""

    type: Literal["message"] = "message"
    step: int = Field(gt=0)
    role: Literal["user", "assistant"]
    content: str
    at: datetime | None = None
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
    at: datetime | None = None
    seconds: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _result_or_error(self) -> Self:
        if self.error is not None and self.result is not None:
            raise ValueError("A tool call has a result or an error, not both.")
        return self


TraceStep = Annotated[MessageStep | ToolCallStep, Field(discriminator="type")]


class Trace(TraceModel):
    """Everything one run did. An empty trace is valid (no messages, no calls).

    `started_at` and each step's `at` are wall-clock times (adapters use UTC),
    or None when the source did not record them. For a tool call `at` is when
    it started, for the agent's reply when it was ready.
    """

    started_at: datetime | None = None
    steps: list[TraceStep] = Field(default_factory=list)
    errors: list[TraceError] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)

    @model_validator(mode="after")
    def _steps_ascend(self) -> Self:
        numbers = [s.step for s in self.steps]
        if any(b <= a for a, b in zip(numbers, numbers[1:], strict=False)):
            raise ValueError("Step numbers must strictly increase.")
        return self

    @classmethod
    def join(cls, parts: Sequence[Trace]) -> Trace:
        """One trace for a conversation: the turns' steps in order, renumbered from 1.

        Errors are concatenated and each gets the number of the part it came
        from as its `turn` (unless it already has one); usage (tokens, seconds,
        unmetered calls) is summed, and `started_at` is the first turn's. No parts
        gives an empty trace.
        """
        steps = [
            step.model_copy(update={"step": number})
            for number, step in enumerate((s for part in parts for s in part.steps), start=1)
        ]
        usage = Usage(
            input_tokens=sum(p.usage.input_tokens for p in parts),
            output_tokens=sum(p.usage.output_tokens for p in parts),
            seconds=sum(p.usage.seconds for p in parts),
            unmetered_calls=sum(p.usage.unmetered_calls for p in parts),
        )
        return cls(
            started_at=parts[0].started_at if parts else None,
            steps=steps,
            errors=[
                e if e.turn is not None else e.model_copy(update={"turn": turn})
                for turn, part in enumerate(parts, start=1)
                for e in part.errors
            ],
            usage=usage,
        )

    def to_jsonl(self) -> str:
        """Serialise as JSON Lines: one line per step, then one `summary` line.

        The summary line carries `errors` and `usage`, so it is always present
        and always last. The result ends with a newline. Output only: stored
        traces stay YAML.
        """
        lines = [step.model_dump_json() for step in self.steps]
        summary = {
            "type": _SUMMARY_TYPE,
            **self.model_dump(mode="json", include={"started_at", "errors", "usage"}),
        }
        lines.append(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
        return "\n".join(lines) + "\n"

    @classmethod
    def from_jsonl(cls, text: str) -> Self:
        """Parse `to_jsonl` output. Blank lines are skipped.

        Raises `ValueError` naming the line for bad JSON, an unknown line type,
        a summary that is not last, or a step that fails validation. A missing
        summary line gives no errors and zero usage.
        """
        steps: list[MessageStep | ToolCallStep] = []
        summary: dict[str, Any] | None = None
        for number, raw in enumerate(text.splitlines(), start=1):
            if not raw.strip():
                continue
            if summary is not None:
                raise ValueError(f"Line {number}: nothing may follow the summary line.")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Line {number}: not valid JSON ({exc.msg}).") from exc
            if not isinstance(data, dict):
                raise ValueError(f"Line {number}: expected a JSON object.")
            if data.get("type") == _SUMMARY_TYPE:
                summary = data
                continue
            try:
                steps.append(_STEP_ADAPTER.validate_python(data))
            except ValidationError as exc:
                raise ValueError(f"Line {number}: {exc}") from exc
        extra = {k: v for k, v in (summary or {}).items() if k != "type"}
        return cls.model_validate({"steps": steps, **extra})


_SUMMARY_TYPE = "summary"
_STEP_ADAPTER: TypeAdapter[MessageStep | ToolCallStep] = TypeAdapter(TraceStep)
