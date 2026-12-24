"""Read a `for_each` dataset and check it against its case (VL-18).

A path ending in `.csv` (any letter case) is CSV; any other path is YAML.
Shared by `vow draft lint` and `vow trial run`, so both report the same
problems. Depends on `core` only, which keeps lint free of import cycles.
Reads files only.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from covenance.core.dataset_schema import Dataset, Scalar
from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.validation import validate_model
from covenance.core.versioning import SUPPORTED_VERSIONS
from covenance.core.yaml_loader import LoadedYaml, load_yaml_file
from covenance.services.csv_rows import load_csv_rows

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def reference_error(case: LoadedYaml, reference: str, root: Path) -> LocatedError | None:
    """Why the case's `for_each` path cannot be used, or None if it names a project file."""
    target = (root / reference).resolve()
    if not target.is_relative_to(root.resolve()):
        return case.error(
            ("for_each",),
            f"`{reference}` points outside the project",
            "Keep data files inside the project directory.",
        )
    if not target.is_file():
        return case.error(
            ("for_each",),
            f"file `{reference}` not found",
            f"Create `{reference}` or fix the path (it is relative to the project directory).",
        )
    return None


def load_rows(case: LoadedYaml, reference: str, root: Path) -> list[dict[str, Scalar]]:
    """The rows of the dataset `reference`. Raises `ConfigError` (exit 3) if unusable."""
    error = reference_error(case, reference, root)
    if error is not None:
        raise ConfigError([error])
    target = (root / reference).resolve()
    if reference.lower().endswith(".csv"):
        return load_csv_rows(target, reference)
    source = load_yaml_file(target, reference)
    return validate_model(source, Dataset, SUPPORTED_VERSIONS).rows


def missing_value_errors(
    case: LoadedYaml, reference: str, template: str, rows: Sequence[dict[str, Scalar]]
) -> list[LocatedError]:
    """One error per row that lacks a value for a `{placeholder}` in `template`."""
    names = set(_PLACEHOLDER.findall(template))
    found: list[LocatedError] = []
    for number, row in enumerate(rows, start=1):
        missing = sorted(names - row.keys())
        if missing:
            listed = ", ".join(f"`{n}`" for n in missing)
            found.append(
                case.error(
                    ("input",),
                    f"row {number} of `{reference}` has no value for {listed}",
                    "Add the column to every row, or fix the placeholder name.",
                )
            )
    return found


def fill(template: str, row: dict[str, Scalar]) -> str:
    """Replace each `{name}` with the row's value; other braces are left alone."""
    return _PLACEHOLDER.sub(lambda match: _text(row[match.group(1)]), template)


def _text(value: Scalar) -> str:
    """YAML-style booleans, so `true` stays `true` rather than Python's `True`."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
