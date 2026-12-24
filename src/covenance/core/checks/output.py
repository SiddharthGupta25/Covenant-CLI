"""Output checks on the agent's final reply (VL-68).

`target: reply` is the last assistant message in the trace and the only target
for now. Messages never quote the reply, because a reply may hold a secret.
A reply that does not meet the promise is `broken`, including a reply that is
not JSON or not a number where one is promised; only a missing reply, which is
missing evidence, is `undecided`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import ConfigDict, Field, field_validator, model_validator

from covenance.core.checks.base import Check, CheckContext, CheckParams, Outcome
from covenance.core.checks.numbers import to_decimal
from covenance.core.trace import MessageStep

_Decision = tuple[bool, str]


class OutputParams(CheckParams):
    """Parameters shared by the output checks."""

    target: Literal["reply"] = "reply"


class ValueParams(OutputParams):
    """A check against one expected text."""

    value: str


class ContainsParams(ValueParams):
    value: str = Field(min_length=1)
    case_sensitive: bool = False


class PatternParams(OutputParams):
    """A check against a regular expression, searched anywhere in the reply."""

    pattern: str = Field(min_length=1)

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, pattern: str) -> str:
        _compile(pattern)
        return pattern


class JsonSchemaParams(OutputParams):
    """The reply must be JSON that validates against a JSON Schema (2020-12).

    Give the schema inline as `schema`, or as `schema_file`, a path inside the
    project that the trial service reads and turns into `schema` before the
    check runs (the core does no file I/O).
    """

    model_config = ConfigDict(populate_by_name=True)

    json_schema: dict[str, Any] | None = Field(default=None, alias="schema")
    schema_file: str | None = Field(default=None, min_length=1)

    @field_validator("json_schema")
    @classmethod
    def _is_a_schema(cls, schema: dict[str, Any] | None) -> dict[str, Any] | None:
        if schema is not None:
            try:
                Draft202012Validator.check_schema(schema)
            except SchemaError as error:
                raise ValueError(f"not a valid JSON Schema: {error.message}") from error
        return schema

    @model_validator(mode="after")
    def _one_source(self) -> JsonSchemaParams:
        if (self.json_schema is None) == (self.schema_file is None):
            raise ValueError("give exactly one of `schema` and `schema_file`")
        return self


class NumericWithinParams(OutputParams):
    """The reply (or the one capture group of `extract`) is a number near `expected`.

    `tolerance` is an amount in `absolute` mode and a fraction of `expected` in
    `relative` mode. The edge itself counts as within.
    """

    expected: float = Field(allow_inf_nan=False)
    tolerance: float = Field(ge=0, allow_inf_nan=False)
    mode: Literal["absolute", "relative"] = "absolute"
    extract: str | None = None

    @field_validator("extract")
    @classmethod
    def _one_group(cls, extract: str | None) -> str | None:
        if extract is not None and _compile(extract).groups != 1:
            raise ValueError("must have exactly one capture group")
        return extract

    @model_validator(mode="after")
    def _relative_needs_nonzero_expected(self) -> NumericWithinParams:
        if self.mode == "relative" and self.expected == 0:
            raise ValueError("relative tolerance needs a non-zero expected value")
        return self


def _compile(pattern: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error as error:
        raise ValueError(f"not a valid regular expression: {error}") from error


def _final_reply(ctx: CheckContext) -> MessageStep | None:
    for step in reversed(ctx.trace.steps):
        if isinstance(step, MessageStep) and step.role == "assistant":
            return step
    return None


def _on_reply(ctx: CheckContext, decide: Callable[[str], _Decision]) -> Outcome:
    """Apply `decide` to the final reply; `(ok, message)` becomes kept or broken at its step."""
    reply = _final_reply(ctx)
    if reply is None:
        return Outcome.undecided("No agent reply in the trace to check.")
    ok, message = decide(reply.content)
    return (Outcome.kept if ok else Outcome.broken)(message, step=reply.step)


def _equals(ctx: CheckContext, p: ValueParams) -> Outcome:
    return _on_reply(
        ctx,
        lambda text: (
            text == p.value,
            "Reply equals the expected text."
            if text == p.value
            else "Reply differs from the expected text.",
        ),
    )


def _contains(ctx: CheckContext, p: ContainsParams) -> Outcome:
    def decide(text: str) -> _Decision:
        found = p.value in text if p.case_sensitive else p.value.casefold() in text.casefold()
        return found, "Reply contains the text." if found else "Reply does not contain the text."

    return _on_reply(ctx, decide)


def _matches(ctx: CheckContext, p: PatternParams) -> Outcome:
    regex = _compile(p.pattern)

    def decide(text: str) -> _Decision:
        found = regex.search(text) is not None
        return found, "Reply matches the pattern." if found else "Reply does not match the pattern."

    return _on_reply(ctx, decide)


def _not_matches(ctx: CheckContext, p: PatternParams) -> Outcome:
    regex = _compile(p.pattern)

    def decide(text: str) -> _Decision:
        found = regex.search(text) is not None
        return (not found), (
            "Reply matches the forbidden pattern." if found else "Reply avoids the pattern."
        )

    return _on_reply(ctx, decide)


def _json_schema(ctx: CheckContext, p: JsonSchemaParams) -> Outcome:
    if p.json_schema is None:
        raise ValueError("schema_file was not resolved to a schema before the run")
    validator = Draft202012Validator(p.json_schema)

    def decide(text: str) -> _Decision:
        try:
            document = json.loads(text)
        except ValueError:
            return False, "Reply is not valid JSON."
        errors = sorted(validator.iter_errors(document), key=lambda e: list(map(str, e.path)))
        if not errors:
            return True, "Reply matches the JSON Schema."
        first = errors[0]
        where = "/".join(str(part) for part in first.absolute_path) or "$"
        return False, f"Reply fails the JSON Schema at {where} ({first.validator})."

    return _on_reply(ctx, decide)


def _numeric_within(ctx: CheckContext, p: NumericWithinParams) -> Outcome:
    expected = Decimal(str(p.expected))
    tolerance = Decimal(str(p.tolerance))
    allowed = tolerance if p.mode == "absolute" else abs(expected) * tolerance
    pattern = _compile(p.extract) if p.extract is not None else None

    def decide(text: str) -> _Decision:
        subject = text
        if pattern is not None:
            found = pattern.search(text)
            if found is None:
                return False, "Reply has no number matching the extract pattern."
            subject = found.group(1)
        actual = to_decimal(subject)
        if actual is None:
            return False, "Reply is not a finite number."
        if abs(actual - expected) <= allowed:
            return True, "Reply number is within tolerance."
        return False, "Reply number is outside tolerance."

    return _on_reply(ctx, decide)


OUTPUT_CHECKS: tuple[Check[Any], ...] = (
    Check("equals", ValueParams, _equals),
    Check("contains", ContainsParams, _contains),
    Check("matches", PatternParams, _matches),
    Check("not_matches", PatternParams, _not_matches),
    Check("json_schema", JsonSchemaParams, _json_schema),
    Check("numeric_within", NumericWithinParams, _numeric_within),
)
