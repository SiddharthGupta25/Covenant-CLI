"""What `/doctor`, `/lint` and `/init` show: the CLI's services, as literal text. No Textual."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from rich.text import Text

from covenance.cli.init_cmd import entry_label
from covenance.cli.output import printable
from covenance.cli.theme import BROKEN, KEPT, MUTED, UNDECIDED, status_glyph
from covenance.cli.tui.commands import DOCTOR, INIT, LINT, Command
from covenance.core.exit_codes import ExitCode, VowError
from covenance.core.located_error import LocatedError
from covenance.services.doctor import exit_code_for, run_checks, to_records
from covenance.services.doctor_checks import build_checks, vow_yaml_problem
from covenance.services.init_plan import Action
from covenance.services.init_writer import init_project, plan_project
from covenance.services.lint import lint_project

_STYLES = {"pass": KEPT, "warn": UNDECIDED, "fail": BROKEN, "created": KEPT, "skipped": MUTED}


@dataclass(frozen=True)
class Item:
    """One row. `status` is the CLI's word for it, such as `pass` or `skipped`."""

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


def _count(number: int) -> str:
    return f"{number} item{'s' if number != 1 else ''}"


def _init(root: Path) -> Report:
    entries = init_project(root)
    items = tuple(Item(entry_label(e, root), e.action.value, "", "") for e in entries)
    created = sum(e.action is Action.CREATE for e in entries)
    summary = f"created {_count(created)}, skipped {len(entries) - created}"
    return Report(INIT.name, items, summary, False)


_BUILDERS: Mapping[Command, Callable[[Path], Report]] = {
    DOCTOR: _doctor,
    LINT: _lint,
    INIT: _init,
}


@dataclass(frozen=True)
class Preview:
    """What `/init` would do. `ask` is False when there is nothing to agree to."""

    report: Report
    ask: bool


def preview_init(root: Path) -> Preview:
    """Plan `/init` in `root` without writing. An error becomes the report, as in `build_report`."""
    try:
        entries = plan_project(root).entries
    except VowError as exc:
        return Preview(Report(INIT.name, (), str(exc), True), False)
    except Exception as exc:  # noqa: BLE001 - the screen must survive any failure
        return Preview(Report(INIT.name, (), _unexpected(exc), True), False)
    items = tuple(
        Item(entry_label(e, root), "create" if e.action is Action.CREATE else "skip", "", "")
        for e in entries
    )
    count = sum(e.action is Action.CREATE for e in entries)
    summary = (
        f"Create {_count(count)} in {root.resolve()}? Existing files are never overwritten."
        if count
        else "Nothing to create: the project is already set up."
    )
    return Preview(Report(INIT.name, items, summary, False), count > 0)


def _unexpected(exc: Exception) -> str:
    return f"unexpected error: {type(exc).__name__}: {exc}"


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
        return Report(command.name, (), _unexpected(exc), True)


def render(report: Report) -> Text:
    """The report as styled text. File content is never read as markup or control codes."""
    text = Text(printable(report.title), style="bold")
    text.append("\n\n")
    for item in report.items:
        style = _STYLES.get(item.status, "")
        badge = f"{status_glyph(item.status)} {item.status}".lstrip()
        text.append(f"{badge}  ", style=f"bold {style}")
        text.append(printable(item.label), style="bold")
        text.append("\n")
        if item.detail:
            text.append(f"    {printable(item.detail)}\n")
        if item.fix:
            text.append(f"    fix: {printable(item.fix)}\n", style=MUTED)
    if report.items:
        text.append("\n")
    text.append(printable(report.summary), style=f"bold {BROKEN if report.failed else KEPT}")
    return text
