"""Unit tests for the common trace model (VL-25)."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError
from ruamel.yaml import YAML

from covenance.core.trace import MessageStep, ToolCallStep, Trace, TraceError, Usage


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


def test_trace_jsonl_round_trip_is_lossless() -> None:
    trace = _sample()

    restored = Trace.from_jsonl(trace.to_jsonl())

    assert restored == trace


def test_trace_jsonl_has_one_line_per_step_then_summary() -> None:
    trace = _sample()

    lines = trace.to_jsonl().splitlines()

    assert len(lines) == len(trace.steps) + 1
    assert [json.loads(line)["type"] for line in lines] == [
        "message",
        "tool_call",
        "tool_call",
        "message",
        "summary",
    ]


def test_trace_jsonl_empty_trace_is_only_summary() -> None:
    text = Trace().to_jsonl()

    assert len(text.splitlines()) == 1
    assert Trace.from_jsonl(text) == Trace()


def test_trace_jsonl_keeps_non_ascii_text_on_one_line() -> None:
    trace = Trace(
        steps=[MessageStep(step=1, role="user", content="line one\nà¤¥à¥ˆà¤‚à¤•à¥à¤¯à¥‚ â‚¹5")]
    )

    assert len(trace.to_jsonl().splitlines()) == 2
    assert Trace.from_jsonl(trace.to_jsonl()) == trace


def test_trace_from_jsonl_missing_summary_gives_default_usage() -> None:
    line = MessageStep(step=1, role="user", content="hi").model_dump_json()

    trace = Trace.from_jsonl(line + "\n\n")

    assert len(trace.steps) == 1
    assert trace.usage == Usage()


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("not json\n", "Line 1: not valid JSON"),
        ("[1]\n", "Line 1: expected a JSON object"),
        ('{"type": "bogus"}\n', "Line 1"),
        (
            '{"type": "summary"}\n{"type": "message", "step": 1, "role": "user", "content": "x"}\n',
            "Line 2: nothing may follow the summary",
        ),
    ],
)
def test_trace_from_jsonl_bad_input_raises_value_error_naming_line(text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Trace.from_jsonl(text)


def test_trace_jsonl_round_trips_timestamps_as_iso_utc() -> None:
    at = datetime(2026, 12, 17, 9, 30, 15, 250000, tzinfo=UTC)
    trace = Trace(
        started_at=at,
        steps=[MessageStep(step=1, role="user", content="hi", at=at)],
    )

    text = trace.to_jsonl()

    first, summary = (json.loads(line) for line in text.splitlines())
    assert first["at"] == "2026-12-17T09:30:15.250000Z"
    assert summary["started_at"] == "2026-12-17T09:30:15.250000Z"
    assert Trace.from_jsonl(text) == trace


def test_join_renumbers_steps_and_sums_usage() -> None:
    from covenance.core.trace import MessageStep, Trace, TraceError, Usage

    a = Trace(
        steps=[MessageStep(step=1, role="user", content="a")],
        errors=[TraceError(kind="E", message="m")],
        usage=Usage(input_tokens=1, output_tokens=2, seconds=0.5),
    )
    b = Trace(
        steps=[MessageStep(step=1, role="user", content="b")],
        usage=Usage(input_tokens=3, output_tokens=4, seconds=1.0),
    )

    joined = Trace.join([a, b])

    assert [s.step for s in joined.steps] == [1, 2]
    assert [(e.kind, e.turn) for e in joined.errors] == [("E", 1)]
    assert (joined.usage.input_tokens, joined.usage.output_tokens) == (4, 6)
    assert joined.usage.seconds == pytest.approx(1.5)


def test_join_of_nothing_is_an_empty_trace() -> None:
    from covenance.core.trace import Trace

    assert Trace.join([]) == Trace()


def test_join_labels_each_error_with_its_turn_and_keeps_an_existing_turn() -> None:
    from covenance.core.trace import Trace, TraceError

    parts = [
        Trace(),
        Trace(errors=[TraceError(kind="A", message="x")]),
        Trace(errors=[TraceError(kind="B", message="y", turn=9)]),
    ]

    joined = Trace.join(parts)

    assert [(e.kind, e.turn) for e in joined.errors] == [("A", 2), ("B", 9)]


def test_trace_error_turn_must_be_positive() -> None:
    from pydantic import ValidationError

    from covenance.core.trace import TraceError

    with pytest.raises(ValidationError):
        TraceError(kind="A", message="x", turn=0)
