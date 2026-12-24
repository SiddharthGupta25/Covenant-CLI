"""Lint a project: validate every YAML file, then check references across files (VL-07, VL-22).

Reads files only. It makes no network calls and, unless `load_checks` is asked
for, never imports or runs project code: YAML is loaded by the safe loader.
`for_each` datasets are validated and checked against the placeholders of each
case that uses them.
"""

from __future__ import annotations

import difflib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Generic, TypeVar

from pydantic import BaseModel

from covenance.core.case_schema import LIVE, Case
from covenance.core.charter_schema import Charter
from covenance.core.checks.registry import CheckRegistry
from covenance.core.dataset_schema import Scalar
from covenance.core.gate_eval import nothing_to_measure
from covenance.core.gate_schema import Gate
from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.project_schema import ProjectConfig
from covenance.core.validation import validate_model
from covenance.core.versioning import SUPPORTED_VERSIONS as SUPPORTED_VERSIONS
from covenance.core.yaml_loader import LoadedYaml, load_yaml_file
from covenance.services.check_files import (
    SCHEMA_FILE_KEY,
    SchemaFileError,
    read_schema_file,
    schema_file_reference,
)
from covenance.services.check_plugins import load_registry
from covenance.services.datasets import load_rows, missing_value_errors, reference_error
from covenance.services.project_checks import add_project_checks, param_errors

VOW_FILE = "vow.yaml"
CHARTER_FILE = "charter.yaml"
GATE_FILE = "gate.yaml"
CASES_DIR = "cases"
LOCAL_PREFIX = "local."

ModelT = TypeVar("ModelT", bound=BaseModel)


@dataclass(frozen=True)
class Loaded(Generic[ModelT]):  # noqa: UP046 - PEP 695 syntax needs Python 3.12; we support 3.11
    """A file that passed schema validation, kept with its source positions."""

    source: LoadedYaml
    model: ModelT


@dataclass(frozen=True)
class LintReport:
    """Every problem found, in file order. Empty `findings` means the project is clean.

    `warnings` are things worth a look that do not make the project invalid, so
    they never affect `clean` or the exit code.
    """

    findings: tuple[LocatedError, ...]
    warnings: tuple[LocatedError, ...] = ()

    @property
    def clean(self) -> bool:
        """True when no error was found (warnings do not count)."""
        return not self.findings

    def to_records(self) -> list[dict[str, str | int | None]]:
        """Stable machine shape of the errors: `[{file, line, field, message, fix}]`."""
        return [_record(f) for f in self.findings]


def _record(f: LocatedError) -> dict[str, str | int | None]:
    return {
        "file": f.file,
        "line": f.line,
        "field": f.field,
        "message": f.message,
        "fix": f.fix,
    }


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


def _live_state_changing(case: Loaded[Case], project: ProjectConfig) -> list[LocatedError]:
    """Warn for each `live` tool declared `changes_state: true`: the case changes real state."""
    found: list[LocatedError] = []
    for tool, spec in case.model.mocks.items():
        declared = project.tools.get(tool)
        if spec != LIVE or declared is None or not declared.changes_state:
            continue
        found.append(
            case.source.error(
                ("mocks", tool),
                f"`{tool}` is `live` and changes state, so this case will change real state",
                "Mock it with `result` or `error`, or keep `live` only against a test environment.",
            )
        )
    return found


def _bad_checks(
    charter: Loaded[Charter],
    root: Path,
    registry: CheckRegistry,
    unjudged: Callable[[str], bool],
) -> list[LocatedError]:
    """Flag promises whose check type is unknown, whose parameters are invalid or whose file is bad.

    Only the static part of a check is judged here; whether it can decide
    (connection level, evidence) is known only at run time.
    """
    found: list[LocatedError] = []
    for index, promise in enumerate(charter.model.promises):
        spec = promise.check
        where = ("promises", index, "check")
        check = registry.get(spec.type)
        if check is None:
            if not unjudged(spec.type):
                found.append(_unknown_check(charter, where, spec.type, registry))
            continue
        errors = param_errors(charter.source, index, spec, check)
        if errors:
            found.extend(errors)
            continue
        reference = schema_file_reference(spec)
        if reference is not None:
            try:
                read_schema_file(root, reference)
            except SchemaFileError as problem:
                found.append(
                    charter.source.error((*where, SCHEMA_FILE_KEY), str(problem), problem.fix)
                )
    return found


def _unknown_check(
    charter: Loaded[Charter], where: tuple[str | int, ...], name: str, registry: CheckRegistry
) -> LocatedError:
    if name.startswith(LOCAL_PREFIX):
        return charter.source.error(
            (*where, "type"),
            f"project check `{name}` is not registered",
            f"Add `{name}: module:function` under `checks` in {VOW_FILE}.",
        )
    reason = registry.unavailable_reason(name)
    if reason is not None:
        return charter.source.error(
            (*where, "type"),
            f"check plugin `{name}` could not be loaded: {reason}",
            "Install or fix the plugin that provides it.",
        )
    return charter.source.error(
        (*where, "type"),
        f"unknown check type `{name}`",
        _suggest(name, registry.names()) or "Use one of the built-in check types or a plugin's.",
    )


class _Datasets:
    """Check each case's `for_each` dataset, reading every file only once."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._rows: dict[Path, list[dict[str, Scalar]] | None] = {}

    def check(self, case: Loaded[Case]) -> list[LocatedError]:
        """Problems with the dataset `case` uses; a broken file is reported the first time only."""
        reference = case.model.for_each
        if reference is None:
            return []
        error = reference_error(case.source, reference, self._root)
        if error is not None:
            return [error]
        target = (self._root / reference).resolve()
        if target not in self._rows:
            try:
                self._rows[target] = load_rows(case.source, reference, self._root)
            except ConfigError as exc:
                self._rows[target] = None
                return list(exc.errors)
        rows = self._rows[target]
        if rows is None:
            return []
        template = case.model.input or ""  # the schema guarantees `input` with `for_each`
        return missing_value_errors(case.source, reference, template, rows)


def _empty_gate_rules(gate: Loaded[Gate], charter: Loaded[Charter]) -> list[LocatedError]:
    """Warn about each gate rule that has nothing to measure: it will always be `undecided`."""
    kinds = {p.kind for p in charter.model.promises}
    found: list[LocatedError] = []
    for parameter in gate.model.parameters:
        reason = nothing_to_measure(parameter, kinds)
        if reason is not None:
            found.append(
                gate.source.error(
                    ("parameters", parameter),
                    f"gate rule `{parameter}` is always undecided: {reason}",
                    "Remove the rule, or add what it needs; until then a `hold` rule "
                    "makes `vow trial run` exit 2.",
                )
            )
    return found


def _load_project_checks(
    project: Loaded[ProjectConfig], root: Path, registry: CheckRegistry
) -> list[LocatedError]:
    """Import the project's checks into `registry`, flagging each one that fails."""
    return [
        project.source.error(
            ("checks", failure.name),
            str(failure),
            "Fix the module or the `module:function` target.",
        )
        for failure in add_project_checks(registry, project.model.checks, root)
    ]


def lint_project(
    root: Path,
    *,
    require_core_files: bool = True,
    registry: CheckRegistry | None = None,
    load_checks: bool = False,
) -> LintReport:
    """Validate the project in `root` and check references between its files.

    `require_core_files` reports a missing `vow.yaml` or `charter.yaml` as a
    problem; callers that report missing files themselves turn it off. A
    cross-file check runs only when both files it compares are valid, so one
    mistake is not reported twice. `registry` holds the known check types (the
    built-in checks plus installed plugins by default).

    `load_checks` imports the project's own checks (running their module code)
    and validates their parameters. Without it a `local.` type only has to be
    registered in `vow.yaml`.
    """
    problems: list[LocatedError] = []
    warnings: list[LocatedError] = []

    project = _present(root, VOW_FILE, ProjectConfig, problems, require_core_files)
    charter = _present(root, CHARTER_FILE, Charter, problems, require_core_files)
    gate = _load(root, GATE_FILE, Gate, problems) if (root / GATE_FILE).is_file() else None
    if gate is not None and charter is not None:
        warnings.extend(_empty_gate_rules(gate, charter))

    if charter is not None:
        known_checks = registry if registry is not None else load_registry().registry
        if load_checks and project is not None:
            problems.extend(_load_project_checks(project, root, known_checks))

        def unjudged(name: str) -> bool:
            """A project check that cannot be judged here, or is already reported."""
            if not name.startswith(LOCAL_PREFIX):
                return False
            # With an unreadable vow.yaml, what is registered is unknown.
            return project is None or name in project.model.checks

        problems.extend(_bad_checks(charter, root, known_checks, unjudged))
    promise_ids = {p.id for p in charter.model.promises} if charter else None
    tools = set(project.model.tools) if project else None
    datasets = _Datasets(root)
    for name in _case_files(root):
        case = _load(root, name, Case, problems)
        if case is None:
            continue
        if promise_ids is not None:
            problems.extend(_unknown_promises(case, promise_ids))
        if tools is not None:
            problems.extend(_unknown_tools(case, tools))
        if project is not None:
            warnings.extend(_live_state_changing(case, project.model))
        problems.extend(datasets.check(case))
    return LintReport(tuple(problems), tuple(warnings))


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
