"""Lint a project: validate every YAML file, then check references across files (VL-07, VL-22).

Reads files only. It makes no network calls and never imports or runs project
code: YAML is loaded by the safe loader and `for_each` files are only checked
for existence.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Generic, TypeVar

from pydantic import BaseModel

from covenant.core.case_schema import Case
from covenant.core.charter_schema import Charter
from covenant.core.gate_schema import Gate
from covenant.core.located_error import ConfigError, LocatedError
from covenant.core.project_schema import ProjectConfig
from covenant.core.validation import validate_model
from covenant.core.yaml_loader import LoadedYaml, load_yaml_file

SUPPORTED_VERSIONS = frozenset({1})
VOW_FILE = "vow.yaml"
CHARTER_FILE = "charter.yaml"
GATE_FILE = "gate.yaml"
CASES_DIR = "cases"

ModelT = TypeVar("ModelT", bound=BaseModel)


@dataclass(frozen=True)
class Loaded(Generic[ModelT]):  # noqa: UP046 - PEP 695 syntax needs Python 3.12; we support 3.11
    """A file that passed schema validation, kept with its source positions."""

    source: LoadedYaml
    model: ModelT


@dataclass(frozen=True)
class LintReport:
    """Every problem found, in file order. Empty means the project is clean."""

    findings: tuple[LocatedError, ...]

    @property
    def clean(self) -> bool:
        """True when no problem was found."""
        return not self.findings

    def to_records(self) -> list[dict[str, str | int | None]]:
        """Stable machine shape: `[{file, line, field, message, fix}]`."""
        return [
            {
                "file": f.file,
                "line": f.line,
                "field": f.field,
                "message": f.message,
                "fix": f.fix,
            }
            for f in self.findings
        ]


def _load(
    root: Path, name: str, model: type[ModelT], problems: list[LocatedError]
) -> Loaded[ModelT] | None:
    """Load and validate one file; on failure add its problems and return None."""
    try:
        source = load_yaml_file(root / name, name)
        return Loaded(source, validate_model(source, model, SUPPORTED_VERSIONS))
    except ConfigError as exc:
        problems.extend(exc.errors)
        return None


def _case_files(root: Path) -> list[str]:
    cases = root / CASES_DIR
    if not cases.is_dir():
        return []
    return [f"{CASES_DIR}/{p.name}" for p in sorted(cases.glob("*.yaml")) if p.is_file()]


def _suggest(name: str, known: Iterable[str]) -> str:
    close = difflib.get_close_matches(name, list(known), n=1)
    return f"Did you mean `{close[0]}`?" if close else ""


def _unknown_promises(case: Loaded[Case], promise_ids: set[str]) -> list[LocatedError]:
    found: list[LocatedError] = []
    for index, promise_id in enumerate(case.model.tests):
        if promise_id in promise_ids:
            continue
        fix = _suggest(promise_id, promise_ids) or f"Add `{promise_id}` to {CHARTER_FILE}."
        found.append(
            case.source.error(
                ("tests", index),
                f"unknown promise `{promise_id}` (not in {CHARTER_FILE})",
                fix,
            )
        )
    return found


def _unknown_tools(case: Loaded[Case], tools: set[str]) -> list[LocatedError]:
    found: list[LocatedError] = []
    for tool in case.model.mocks:
        if tool in tools:
            continue
        fix = _suggest(tool, tools) or f"Declare `{tool}` under `tools` in {VOW_FILE}."
        found.append(
            case.source.error(
                ("mocks", tool),
                f"unknown tool `{tool}` (not declared in {VOW_FILE})",
                fix,
            )
        )
    return found


def _missing_file(case: Loaded[Case], root: Path) -> list[LocatedError]:
    reference = case.model.for_each
    if reference is None:
        return []
    path = ("for_each",)
    target = (root / reference).resolve()
    if not target.is_relative_to(root.resolve()):
        return [
            case.source.error(
                path,
                f"`{reference}` points outside the project",
                "Keep data files inside the project directory.",
            )
        ]
    if not target.is_file():
        return [
            case.source.error(
                path,
                f"file `{reference}` not found",
                f"Create `{reference}` or fix the path (it is relative to the project directory).",
            )
        ]
    return []


def lint_project(root: Path, *, require_core_files: bool = True) -> LintReport:
    """Validate the project in `root` and check references between its files.

    `require_core_files` reports a missing `vow.yaml` or `charter.yaml` as a
    problem; callers that report missing files themselves turn it off. A
    cross-file check runs only when both files it compares are valid, so one
    mistake is not reported twice.
    """
    problems: list[LocatedError] = []

    project = _present(root, VOW_FILE, ProjectConfig, problems, require_core_files)
    charter = _present(root, CHARTER_FILE, Charter, problems, require_core_files)
    if (root / GATE_FILE).is_file():
        _load(root, GATE_FILE, Gate, problems)

    promise_ids = {p.id for p in charter.model.promises} if charter else None
    tools = set(project.model.tools) if project else None
    for name in _case_files(root):
        case = _load(root, name, Case, problems)
        if case is None:
            continue
        if promise_ids is not None:
            problems.extend(_unknown_promises(case, promise_ids))
        if tools is not None:
            problems.extend(_unknown_tools(case, tools))
        problems.extend(_missing_file(case, root))
    return LintReport(tuple(problems))


def _present(
    root: Path,
    name: str,
    model: type[ModelT],
    problems: list[LocatedError],
    required: bool,
) -> Loaded[ModelT] | None:
    """Like `_load`, but a file that is absent is a problem only when `required`."""
    if not (root / name).is_file() and not required:
        return None
    return _load(root, name, model, problems)
