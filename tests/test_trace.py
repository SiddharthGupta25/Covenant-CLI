"""Unit tests for the common trace model (VL-25)."""

from __future__ import annotations

import io
from typing import Any

import pytest
from pydantic import ValidationError
from ruamel.yaml import YAML

from covenant.core.trace import MessageStep, ToolCallStep, Trace, TraceError, Usage


def _sample() -> Trace:
    return Trace(
        steps=[
            MessageStep(step=1, role="user", content="Change my flight."),
            ToolCallStep(
                step=2, tool="flights.search", args={"to": "PNQ"}, result={"count": 2}, seconds=0.4
            ),
            ToolCallStep(
                step=3,
                tool="payments.charge",
                args={"amount": 5400},
                error=TraceError(kind="timeout", message="no answer"),
                mocked=True,
            ),
            MessageStep(step=4, role="assistant", content="Done."),
        ],
        errors=[TraceError(kind="tool_error", message="payments.charge failed")],
        usage=Usage(input_tokens=410, output_tokens=62, seconds=2.4),
    )


def test_trace_json_round_trip_is_lossless() -> None:
    trace = _sample()

    restored = Trace.model_validate_json(trace.model_dump_json())

    assert restored == trace


def test_trace_yaml_round_trip_is_lossless() -> None:
    trace = _sample()
    buffer = io.StringIO()
    YAML(typ="safe").dump(trace.model_dump(mode="json"), buffer)

    restored = Trace.model_validate(YAML(typ="safe").load(buffer.getvalue()))

    assert restored == trace


def test_trace_empty_is_valid() -> None:
    trace = Trace()

    assert trace.steps == []
    assert trace.usage == Usage()


def test_trace_is_immutable() -> None:
    trace = _sample()

    with pytest.raises(ValidationError):
        trace.usage = Usage()  # type: ignore[misc]


@pytest.mark.parametrize(
    "field, value",
    [
        ("input_tokens", -1),
        ("output_tokens", -1),
        ("seconds", -0.001),
    ],
)
def test_usage_negative_values_rejected(field: str, value: float) -> None:
    with pytest.raises(ValidationError, match=field):
        Usage(**{field: value})


@pytest.mark.parametrize("value", [0, 0.0])
def test_usage_zero_is_accepted(value: float) -> None:
    usage = Usage(input_tokens=int(value), output_tokens=int(value), seconds=value)

    assert usage.seconds == 0


def test_step_negative_duration_rejected() -> None:
    with pytest.raises(ValidationError, match="seconds"):
        ToolCallStep(step=1, tool="a", seconds=-1)


@pytest.mark.parametrize("step", [0, -1])
def test_step_number_must_be_positive(step: int) -> None:
    with pytest.raises(ValidationError, match="step"):
        MessageStep(step=step, role="user", content="hi")


@pytest.mark.parametrize("numbers", [[1, 1], [2, 1], [1, 3, 2]])
def test_trace_step_numbers_must_increase(numbers: list[int]) -> None:
    steps: list[Any] = [MessageStep(step=n, role="user", content="x") for n in numbers]

    with pytest.raises(ValidationError, match="strictly increase"):
        Trace(steps=steps)


def test_tool_call_with_result_and_error_rejected() -> None:
    with pytest.raises(ValidationError, match="not both"):
        ToolCallStep(step=1, tool="a", result=1, error=TraceError(kind="x", message="y"))


def test_trace_unknown_key_rejected() -> None:
    with pytest.raises(ValidationError, match="extra"):
        Trace.model_validate({"steps": [], "bogus": 1})


def test_trace_unknown_step_type_rejected() -> None:
    with pytest.raises(ValidationError):
        Trace.model_validate({"steps": [{"type": "nope", "step": 1}]})
