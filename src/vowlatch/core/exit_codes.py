"""Documented process exit codes and the error types that map onto them."""

from __future__ import annotations

from enum import IntEnum


class ExitCode(IntEnum):
    """Exit codes shared by every command."""

    OK = 0
    PROMISE_BROKEN = 1
    UNDECIDED = 2
    USAGE_ERROR = 3
    ENVIRONMENT_FAILURE = 4
    VERIFICATION_FAILURE = 5


class VowError(Exception):
    """Base error carrying the exit code the process should end with."""

    exit_code: ExitCode = ExitCode.ENVIRONMENT_FAILURE


class UsageError(VowError):
    """Bad usage, configuration or charter."""

    exit_code = ExitCode.USAGE_ERROR


class EnvironmentFailure(VowError):
    """Agent, tool or environment failure."""

    exit_code = ExitCode.ENVIRONMENT_FAILURE


class VerificationFailure(VowError):
    """Ledger or bundle verification failure."""

    exit_code = ExitCode.VERIFICATION_FAILURE


class VerdictExit(VowError):
    """Raised by commands to end with a verdict code (broken or undecided)."""

    def __init__(self, code: ExitCode, message: str = "") -> None:
        super().__init__(message)
        self.exit_code = code
