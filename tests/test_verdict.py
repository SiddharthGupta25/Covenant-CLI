"""Tests for the verdict model (VL-69)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from covenance.core.verdict import Verdict, VerdictStatus, broken, kept, undecided


def test_kept_records_check_inputs_and_deciding_step() -> None:
    verdict = kept(
        promise="refund-once",
        case="refund-happy",
        check="max_calls",
        inputs={"tool": "issue_refund", "value": 1},
        step=4,
        message="issue_refund called 1 time(s), limit 1.",
    )

    assert verdict.status is VerdictStatus.KEPT
    assert verdict.promise == "refund-once"
    assert verdict.case == "refund-happy"
    assert verdict.check == "max_calls"
    assert verdict.inputs == {"tool": "issue_refund", "value": 1}
    assert verdict.step == 4


def test_broken_records_the_deciding_step() -> None:
    verdict = broken(
        promise="p-1", case="c-1", check="called_before", inputs={}, step=3, message="late"
    )

    assert verdict.status is VerdictStatus.BROKEN
    assert verdict.step == 3


def test_undecided_has_no_step_by_default() -> None:
    verdict = undecided(promise="p-1", case="c-1", check="max_steps", message="no evidence")

    assert verdict.status is VerdictStatus.UNDECIDED
    assert verdict.step is None
    assert verdict.inputs == {}


def test_undecided_with_a_step_is_rejected() -> None:
    with pytest.raises(ValidationError, match="undecided"):
        Verdict(
            promise="p-1",
            case="c-1",
            status=VerdictStatus.UNDECIDED,
            check="x",
            step=2,
            message="m",
        )


@pytest.mark.parametrize("step", [0, -1])
def test_step_must_be_positive(step: int) -> None:
    with pytest.raises(ValidationError):
        kept(promise="p-1", case="c-1", check="x", inputs={}, step=step, message="m")


def test_verdict_is_frozen() -> None:
    verdict = undecided(promise="p-1", case="c-1", check="x", message="m")

    with pytest.raises(ValidationError):
        verdict.message = "changed"  # type: ignore[misc]


def test_unknown_field_is_rejected() -> None:
    data: dict[str, Any] = {
        "promise": "p-1",
        "case": "c-1",
        "status": "kept",
        "check": "x",
        "message": "m",
        "extra": 1,
    }

    with pytest.raises(ValidationError):
        Verdict.model_validate(data)


def test_verdict_round_trips_through_plain_data() -> None:
    verdict = broken(
        promise="p-1", case="c-1", check="equals", inputs={"value": "a"}, step=2, message="m"
    )

    dumped = verdict.model_dump(mode="json")

    assert dumped["status"] == "broken"
    assert Verdict.model_validate(dumped) == verdict
