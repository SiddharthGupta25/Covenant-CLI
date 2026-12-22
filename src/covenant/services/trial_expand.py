"""Turn a selected case into the concrete runs `vow trial run` performs (VL-18).

A plain case is one run. A `for_each` case is one run per dataset row, with the
row's values put into the `input` template. Reads files only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from covenant.core.dataset_schema import Dataset, Scalar
from covenant.core.located_error import ConfigError, LocatedError
from covenant.core.validation import validate_model
from covenant.core.yaml_loader import load_yaml_file
from covenant.services.lint import SUPPORTED_VERSIONS
from covenant.services.trial_select import ProjectCase

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


@dataclass(frozen=True)
class CaseRun:
    """One run of a case: what to say and the name its trace is saved under."""

    case: ProjectCase
    run_id: str
    """The case id, or `<case-id>--<row>` (row counted from 1) for a dataset row."""
    messages: tuple[str, ...]
    """User messages in order; one for `input`, several for `turns`."""


def expand_case(case: ProjectCase, root: Path) -> list[CaseRun]:
    """The runs for `case`. Raises `ConfigError` (exit 3) for a bad dataset or template."""
    model = case.model
    if model.for_each is None:
        messages = (model.input,) if model.input is not None else tuple(t.user for t in model.turns)
        return [CaseRun(case, model.id, messages)]
    template = model.input or ""  # the schema guarantees `input` with `for_each`
    rows = load_rows(case, root)
    runs: list[CaseRun] = []
    problems: list[LocatedError] = []
    for number, row in enumerate(rows, start=1):
        missing = sorted({n for n in _PLACEHOLDER.findall(template) if n not in row})
        if missing:
            names = ", ".join(f"`{n}`" for n in missing)
            problems.append(
                case.source.error(
                    ("input",),
                    f"row {number} of `{model.for_each}` has no value for {names}",
                    "Add the column to every row, or fix the placeholder name.",
                )
            )
            continue
        runs.append(CaseRun(case, f"{model.id}--{number}", (_fill(template, row),)))
    if problems:
        raise ConfigError(problems)
    return runs


def _fill(template: str, row: dict[str, Scalar]) -> str:
    """Replace each `{name}` with the row's value; other braces are left alone."""
    return _PLACEHOLDER.sub(lambda match: _text(row[match.group(1)]), template)


def _text(value: Scalar) -> str:
    """YAML-style booleans, so `true` stays `true` rather than Python's `True`."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def load_rows(case: ProjectCase, root: Path) -> list[dict[str, Scalar]]:
    """The dataset rows of a `for_each` case. Raises `ConfigError` (exit 3) if unusable."""
    reference = case.model.for_each or ""
    target = (root / reference).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ConfigError(
            [
                case.source.error(
                    ("for_each",),
                    f"`{reference}` points outside the project",
                    "Keep data files inside the project directory.",
                )
            ]
        )
    if not target.is_file():
        raise ConfigError(
            [
                case.source.error(
                    ("for_each",),
                    f"file `{reference}` not found",
                    f"Create `{reference}` or fix the path (relative to the project directory).",
                )
            ]
        )
    source = load_yaml_file(target, reference)
    return validate_model(source, Dataset, SUPPORTED_VERSIONS).rows
