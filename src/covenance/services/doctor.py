"""Doctor core: a common result type and a runner for small independent checks."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum

from covenance.core.exit_codes import ExitCode


class Status(StrEnum):
    """Outcome of one check. A warn never fails the run."""

    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True)
class CheckResult:
    """One check outcome. `fix` is empty only when the check passed."""

    name: str
    status: Status
    detail: str
    fix: str


Check = Callable[[], CheckResult]


def _name_of(check: Check) -> str:
    return getattr(check, "__name__", repr(check)).removeprefix("check_")


def run_checks(checks: Iterable[Check]) -> tuple[CheckResult, ...]:
    """Run checks in order. A check that raises is reported as a failure, not a crash."""
    results: list[CheckResult] = []
    for check in checks:
        try:
            results.append(check())
        except Exception as exc:  # noqa: BLE001 - a broken check must not hide the others
            results.append(
                CheckResult(
                    name=_name_of(check),
                    status=Status.FAIL,
                    detail=f"check crashed: {exc}",
                    fix="Re-run with --verbose and report this if it persists.",
                )
            )
    return tuple(results)


def exit_code_for(results: Iterable[CheckResult]) -> ExitCode:
    """Exit 4 if any check failed, else 0. Missing/invalid config (3) is decided by the caller."""
    if any(r.status is Status.FAIL for r in results):
        return ExitCode.ENVIRONMENT_FAILURE
    return ExitCode.OK


def to_records(results: Iterable[CheckResult]) -> list[dict[str, str]]:
    """Stable machine shape: `[{name, status, detail, fix}]`."""
    return [
        {"name": r.name, "status": r.status.value, "detail": r.detail, "fix": r.fix}
        for r in results
    ]
