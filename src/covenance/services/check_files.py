"""Read the files that checks refer to, such as a `json_schema` check's `schema_file`.

The check framework in `core/` is pure, so the files are read here: lint
reports a bad reference with its position, and a trial replaces `schema_file`
by the inline `schema` before any check runs.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from covenance.core.charter_schema import Charter, CheckSpec, Promise
from covenance.core.exit_codes import UsageError

SCHEMA_FILE_KEY = "schema_file"
JSON_SCHEMA_CHECK = "json_schema"


class SchemaFileError(Exception):
    """A `schema_file` cannot be used. `fix` says what to do about it."""

    def __init__(self, message: str, fix: str) -> None:
        super().__init__(message)
        self.fix = fix


def read_schema_file(root: Path, reference: str) -> dict[str, Any]:
    """Load the JSON Schema at `reference`, a path relative to the project `root`.

    Raises `SchemaFileError` if it is outside the project, missing, not JSON,
    not an object or not a valid JSON Schema.
    """
    target = (root / reference).resolve()
    if not target.is_relative_to(root.resolve()):
        raise SchemaFileError(
            f"`{reference}` points outside the project",
            "Keep schema files inside the project directory.",
        )
    if not target.is_file():
        raise SchemaFileError(
            f"schema file `{reference}` not found",
            f"Create `{reference}` or fix the path (it is relative to the project directory).",
        )
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise SchemaFileError(
            f"schema file `{reference}` is not valid JSON ({error})",
            "Fix the JSON syntax in the file.",
        ) from error
    if not isinstance(loaded, dict):
        raise SchemaFileError(
            f"schema file `{reference}` must hold a JSON object",
            'A JSON Schema is an object such as {"type": "object"}.',
        )
    try:
        Draft202012Validator.check_schema(loaded)
    except SchemaError as error:
        raise SchemaFileError(
            f"schema file `{reference}` is not a valid JSON Schema: {error.message}",
            "Fix the schema (JSON Schema 2020-12).",
        ) from error
    return loaded


def schema_file_reference(spec: CheckSpec) -> str | None:
    """The `schema_file` of a `json_schema` check, or None if it has none (or a bad one)."""
    reference = spec.params.get(SCHEMA_FILE_KEY)
    if spec.type == JSON_SCHEMA_CHECK and isinstance(reference, str) and reference:
        return reference
    return None


def resolve_schema_files(charter: Charter, root: Path) -> Charter:
    """A copy of `charter` whose `schema_file` references are replaced by inline schemas.

    Raises `UsageError` (exit 3) naming the promise whose file cannot be used.
    """
    promises: list[Promise] = []
    for promise in charter.promises:
        reference = schema_file_reference(promise.check)
        if reference is None:
            promises.append(promise)
            continue
        try:
            schema = read_schema_file(root, reference)
        except SchemaFileError as error:
            raise UsageError(f"Promise `{promise.id}`: {error} {error.fix}") from error
        params = {k: v for k, v in promise.check.params.items() if k != SCHEMA_FILE_KEY}
        check = CheckSpec.model_validate({"type": promise.check.type, **params, "schema": schema})
        promises.append(promise.model_copy(update={"check": check}))
    return charter.model_copy(update={"promises": promises})
