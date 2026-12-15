"""Unit tests for the doctor result type, runner and exit-code mapping."""

from __future__ import annotations

import pytest

from covenant.core.exit_codes import ExitCode
from covenant.services.doctor import (
    CheckResult,
    Status,
    exit_code_for,
    run_checks,
    to_records,
)


def _ok() -> CheckResult:
    return CheckResult("ok", Status.PASS, "fine", "")


def _warn() -> CheckResult:
    return CheckResult("warn", Status.WARN, "meh", "tidy up")


def _fail() -> CheckResult:
    return CheckResult("bad", Status.FAIL, "broken", "fix it")


def test_run_checks_keeps_order_of_checks() -> None:
    results = run_checks([_ok, _warn, _fail])

    assert [r.name for r in results] == ["ok", "warn", "bad"]


def test_run_checks_empty_list_returns_empty_tuple() -> None:
    assert run_checks([]) == ()


def test_run_checks_raising_check_becomes_fail_with_fix() -> None:
    def boom() -> CheckResult:
        raise OSError("disk gone")

    (result,) = run_checks([boom])

    assert result.status is Status.FAIL
    assert "disk gone" in result.detail
    assert result.fix


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        ((), ExitCode.OK),
        ((_ok(),), ExitCode.OK),
        ((_ok(), _warn()), ExitCode.OK),
        ((_ok(), _fail()), ExitCode.ENVIRONMENT_FAILURE),
    ],
)
def test_exit_code_for_maps_statuses(results: tuple[CheckResult, ...], expected: ExitCode) -> None:
    assert exit_code_for(results) is expected


def test_to_records_has_stable_keys_and_string_status() -> None:
    records = to_records((_warn(),))

    assert records == [{"name": "warn", "status": "warn", "detail": "meh", "fix": "tidy up"}]
