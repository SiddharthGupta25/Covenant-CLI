"""Errors that point at a place in a user file (VL-07).

Pure data and formatting: no I/O, no YAML or Pydantic imports.
"""

from __future__ import annotations

from dataclasses import dataclass

from covenance.core.exit_codes import ExitCode, UsageError


@dataclass(frozen=True)
class LocatedError:
    """One problem in one file.

    `line` and `column` are 1-based; `None` means the position is unknown
    (for example an empty file). `field` is a dotted path such as
    `promises[1].kind`, or empty when the problem concerns the whole file.
    """

    file: str
    message: str
    line: int | None = None
    column: int | None = None
    field: str = ""
    fix: str = ""

    def location(self) -> str:
        """Render `file`, `file:line` or `file:line:column`."""
        if self.line is None:
            return self.file
        if self.column is None:
            return f"{self.file}:{self.line}"
        return f"{self.file}:{self.line}:{self.column}"

    def render(self) -> str:
        """One human-readable block: location, field, message and fix."""
        subject = f" [{self.field}]" if self.field else ""
        text = f"{self.location()}{subject}: {self.message}"
        if self.fix:
            text += f"\n  fix: {self.fix}"
        return text


class ConfigError(UsageError):
    """A config, charter or case file is invalid (exit 3).

    Holds every problem found so callers can report them together.
    """

    exit_code = ExitCode.USAGE_ERROR

    def __init__(self, errors: list[LocatedError]) -> None:
        if not errors:
            raise ValueError("ConfigError needs at least one LocatedError")
        self.errors: tuple[LocatedError, ...] = tuple(errors)
        super().__init__("\n".join(e.render() for e in self.errors))
