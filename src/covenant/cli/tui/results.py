"""What `/doctor` and `/lint` show: the CLI's services, as literal text. No Textual."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from rich.text import Text

from covenant.cli.output import printable
from covenant.cli.theme import BROKEN, KEPT, MUTED, UNDECIDED, status_glyph
from covenant.cli.tui.commands import DOCTOR, LINT, Command
from covenant.core.exit_codes import ExitCode, VowError
from covenant.core.located_error import LocatedError
from covenant.services.doctor import exit_code_for, run_checks, to_records
from covenant.services.doctor_checks import build_checks, vow_yaml_problem
from covenant.services.lint import lint_project

_STYLES = {"pass": KEPT, "warn": UNDECIDED, "fail": BROKEN}


@dataclass(frozen=True)
class Item:
    """One row. `status` is `pass`, `warn` or `fail`, as `vow doctor` words them."""

    label: str
    status: str
    detail: str
    fix: str


@dataclass(frozen=True)
class Report:
    """The result of one command. `failed` marks a `summary` that reports a problem."""

    title: str
    items: tuple[Item, ...]
    summary: str
    failed: bool


def _doctor(root: Path) -> Report:
    results = run_checks(build_checks(root))
    items = tuple(
        Item(row["name"], row["status"], row["detail"], row["fix"]) for row in to_records(results)
    )
    problem = vow_yaml_problem(root)
    if problem is None and exit_code_for(results) is not ExitCode.OK:
        problem = "one or more checks failed"
    return Report(DOCTOR.name, items, problem or "all checks passed", problem is not None)


def _located(error: LocatedError, status: str) -> Item:
    where = error.file if error.line is None else f"{error.file}:{error.line}"
    field = f" [{error.field}]" if error.field else ""
    return Item(f"{where}{field}", status, error.message, error.fix)


def _lint(root: Path) -> Report:
    report = lint_project(root)
    items = tuple(_located(error, "fail") for error in report.findings) + tuple(
        _located(warning, "warn") for warning in report.warnings
    )
    count = len(report.findings)
    summary = f"{count} lint error{'s' if count != 1 else ''}" if count else "no problems found"
    return Report(LINT.name, items, summary, not report.clean)


_BUILDERS: Mapping[Command, Callable[[Path], Report]] = {DOCTOR: _doctor, LINT: _lint}


def has_report(command: Command) -> bool:
    """True when `build_report` can run `command`."""
    return command in _BUILDERS


def build_report(command: Command, root: Path) -> Report:
    """Run `command` on the project in `root`. An error becomes the report, never a traceback.

    Raises:
        KeyError: `command` has no report; check `has_report` first.
    """
    builder = _BUILDERS[command]
    try:
        return builder(root)
    except VowError as exc:
        return Report(command.name, (), str(exc), True)
    except Exception as exc:  # noqa: BLE001 - the screen must survive any failure
        return Report(command.name, (), f"unexpected error: {type(exc).__name__}: {exc}", True)


def render(report: Report) -> Text:
    """The report as styled text. File content is never read as markup or control codes."""
    text = Text(printable(report.title), style="bold")
    text.append("\n\n")
    for item in report.items:
        style = _STYLES.get(item.status, "")
        text.append(f"{status_glyph(item.status)} {item.status}  ", style=f"bold {style}")
        text.append(printable(item.label), style="bold")
        text.append(f"\n    {printable(item.detail)}\n")
        if item.fix:
            text.append(f"    fix: {printable(item.fix)}\n", style=MUTED)
    if report.items:
        text.append("\n")
    text.append(printable(report.summary), style=f"bold {BROKEN if report.failed else KEPT}")
    return text
