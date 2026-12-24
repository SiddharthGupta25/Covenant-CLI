"""Unit tests for covenance.core.exit_codes."""

from __future__ import annotations

import pytest

from covenance.core.exit_codes import (
    EnvironmentFailure,
    ExitCode,
    UsageError,
    VerdictExit,
    VerificationFailure,
    VowError,
)


@pytest.mark.parametrize(
    ("member", "value"),
    [
        (ExitCode.OK, 0),
        (ExitCode.PROMISE_BROKEN, 1),
        (ExitCode.UNDECIDED, 2),
        (ExitCode.USAGE_ERROR, 3),
        (ExitCode.ENVIRONMENT_FAILURE, 4),
        (ExitCode.VERIFICATION_FAILURE, 5),
    ],
)
def test_exit_code_member_has_documented_value(member: ExitCode, value: int) -> None:
    assert int(member) == value


def test_exit_code_enum_has_exactly_six_members() -> None:
    assert len(ExitCode) == 6


@pytest.mark.parametrize(
    ("error_type", "expected"),
    [
        (VowError, ExitCode.ENVIRONMENT_FAILURE),
        (UsageError, ExitCode.USAGE_ERROR),
        (EnvironmentFailure, ExitCode.ENVIRONMENT_FAILURE),
        (VerificationFailure, ExitCode.VERIFICATION_FAILURE),
    ],
)
def test_vow_error_subclass_maps_to_expected_exit_code(
    error_type: type[VowError], expected: ExitCode
) -> None:
    error = error_type("boom")

    assert error.exit_code == expected
    assert str(error) == "boom"


@pytest.mark.parametrize("code", [ExitCode.PROMISE_BROKEN, ExitCode.UNDECIDED])
def test_verdict_exit_given_code_carries_that_code(code: ExitCode) -> None:
    error = VerdictExit(code, "needs evidence")

    assert error.exit_code == code
    assert str(error) == "needs evidence"


def test_verdict_exit_without_message_has_empty_message() -> None:
    assert str(VerdictExit(ExitCode.UNDECIDED)) == ""


def test_verdict_exit_does_not_change_class_default_code() -> None:
    VerdictExit(ExitCode.PROMISE_BROKEN)

    assert VerdictExit.exit_code == ExitCode.ENVIRONMENT_FAILURE


def test_verdict_exit_is_a_vow_error() -> None:
    with pytest.raises(VowError):
        raise VerdictExit(ExitCode.PROMISE_BROKEN)
