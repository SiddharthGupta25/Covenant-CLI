"""Unit tests for the pure redactor (VL-40, VL-62)."""

from __future__ import annotations

from typing import Any

import pytest

from covenance.core.redaction import MASK, Redactor
from covenance.core.trace import MessageStep, ToolCallStep, Trace, TraceError, Usage
from covenance.core.verdict import broken

_CARD = "4111111111111111"
_CARD_PATTERN = r"\d{16}"


@pytest.mark.parametrize(
    ("patterns", "text", "expected"),
    [
        ([], f"card {_CARD}", f"card {_CARD}"),
        ([_CARD_PATTERN], "", ""),
        ([_CARD_PATTERN], f"{_CARD} and {_CARD}.", f"{MASK} and {MASK}."),
        ([r"abc", r"bcd"], "xabcdx", f"x{MASK}x"),
        ([r"sk-\w+", r"key \S+"], "key sk-123", MASK),
        ([r"a", r"b"], "ab", f"{MASK}{MASK}"),
        ([r"[A-Z]+", r"\d+"], "AB 12", f"{MASK} {MASK}"),
        ([r"x*"], "abc", "abc"),
    ],
)
def test_redactor_text_masks_pattern_matches(patterns: list[str], text: str, expected: str) -> None:
    assert Redactor(patterns=patterns).text(text) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (True, True),
        (7, 7),
        (int(_CARD), MASK),
        ({}, {}),
        ([], []),
        ({"email": "a@b.test"}, {"email": MASK}),
        ({"EMail": "a@b.test"}, {"EMail": MASK}),
        ({"email_sent": True}, {"email_sent": True}),
        ({"a": [{"b": {"email": {"to": "x"}}}]}, {"a": [{"b": {"email": MASK}}]}),
        ({"email": None}, {"email": MASK}),
        ((_CARD, [f"n={_CARD}"]), [MASK, [f"n={MASK}"]]),
        ({1: _CARD}, {1: MASK}),
    ],
)
def test_redactor_value_masks_fields_and_patterns_at_any_depth(value: Any, expected: Any) -> None:
    redactor = Redactor(fields=["email"], patterns=[_CARD_PATTERN])

    assert redactor.value(value) == expected


def test_redactor_value_masked_keys_that_collide_keep_every_entry() -> None:
    redactor = Redactor(patterns=[_CARD_PATTERN])

    masked = redactor.value({_CARD: 1, "5500000000000004": 2})

    assert masked == {MASK: 1, f"{MASK} (2)": 2}


def test_redactor_value_without_rules_returns_an_equal_copy() -> None:
    value = {"a": [1, "two"]}

    copy = Redactor().value(value)

    assert copy == value
    assert copy is not value
    assert copy["a"] is not value["a"]


def _trace() -> Trace:
    return Trace(
        steps=[
            MessageStep(step=1, role="user", content=f"charge {_CARD}"),
            ToolCallStep(
                step=2,
                tool="pay",
                args={"card_number": _CARD, "notes": [f"card {_CARD}"]},
                result={"receipt": {"card_number": _CARD}, "amount": 5},
            ),
            ToolCallStep(
                step=3,
                tool="pay",
                error=TraceError(kind="ValueError", message=f"bad card {_CARD}"),
            ),
            MessageStep(step=4, role="assistant", content=f"charged {_CARD}"),
        ],
        errors=[TraceError(kind="RuntimeError", message=f"failed on {_CARD}", turn=1)],
        usage=Usage(input_tokens=3),
    )


def test_redactor_trace_leaves_no_matched_value_anywhere() -> None:
    redactor = Redactor(fields=["card_number"], patterns=[_CARD_PATTERN])

    masked = redactor.trace(_trace())

    assert _CARD not in masked.to_jsonl()
    assert masked.errors[0].turn == 1
    assert masked.usage.input_tokens == 3


def test_redactor_trace_does_not_change_the_original() -> None:
    trace = _trace()

    Redactor(fields=["card_number"], patterns=[_CARD_PATTERN]).trace(trace)

    assert trace == _trace()


def test_redactor_trace_field_rules_do_not_mask_trace_structure() -> None:
    redactor = Redactor(fields=["content", "tool", "message", "args", "result"])

    assert redactor.trace(_trace()) == _trace()


def test_redactor_trace_result_models_are_masked_by_field() -> None:
    trace = Trace(steps=[ToolCallStep(step=1, tool="t", result=Usage(input_tokens=9))])

    masked = Redactor(fields=["input_tokens"]).trace(trace)

    step = masked.steps[0]
    assert isinstance(step, ToolCallStep)
    assert step.result["input_tokens"] == MASK


def test_redactor_trace_empty_trace_is_unchanged() -> None:
    assert Redactor(patterns=[_CARD_PATTERN]).trace(Trace()) == Trace()


def _email_trace(value: Any, reply: str) -> Trace:
    return Trace(
        steps=[
            ToolCallStep(step=1, tool="send", args={"email": value}),
            MessageStep(step=2, role="assistant", content=reply),
        ]
    )


@pytest.mark.parametrize(
    ("value", "reply", "expected"),
    [
        ("a@b.test", "sent to A@B.test.", f"sent to {MASK}."),
        ({"work": ["a@b.test"]}, "a@b.test work", f"{MASK} {MASK}"),
        (987654, "code 987654", f"code {MASK}"),
        ("a.+b", "aaab a.+b", f"aaab {MASK}"),
        ("abc", "abc", "abc"),
        (True, "True", "True"),
        (None, "None", "None"),
    ],
)
def test_redactor_for_trace_masks_field_values_wherever_they_reappear(
    value: Any, reply: str, expected: str
) -> None:
    trace = _email_trace(value, reply)

    masked = Redactor(fields=["email"]).for_trace(trace).trace(trace)

    assert masked.steps[1].content == expected  # type: ignore[union-attr]


def test_redactor_for_trace_leaves_the_base_redactor_unchanged() -> None:
    base = Redactor(fields=["email"])

    base.for_trace(_email_trace("a@b.test", "hi"))

    assert base.text("a@b.test") == "a@b.test"


def test_redactor_verdict_masks_message_and_inputs_only() -> None:
    verdict = broken(
        promise="p-1",
        case="c",
        check="argument_equals",
        message=f"saw {_CARD}",
        inputs={"value": _CARD},
        step=2,
    )

    masked = Redactor(patterns=[_CARD_PATTERN]).verdict(verdict)

    assert masked.message == f"saw {MASK}"
    assert masked.inputs == {"value": MASK}
    assert (masked.status, masked.step) == (verdict.status, 2)
