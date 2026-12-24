"""Validate a loaded YAML file against a Pydantic model (VL-05, VL-07).

Pydantic errors are mapped onto `LocatedError` so each one names the file,
line, column and dotted field path (for example `promises[1].kind`).
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.versioning import check_version
from covenance.core.yaml_loader import FieldPath, LoadedYaml

ModelT = TypeVar("ModelT", bound=BaseModel)

_VALUE_ERROR_PREFIX = "Value error, "
_GENERIC_FIX = "Change the value to match the documented format for this field."


def _field_path(loc: tuple[int | str, ...]) -> FieldPath:
    return tuple(loc)


def _fix_for(error: ErrorDetails, path: FieldPath) -> str:
    kind = error["type"]
    leaf = path[-1] if path else "value"
    custom_fix = (error.get("ctx") or {}).get("fix")
    if isinstance(custom_fix, str):
        return custom_fix
    if kind == "missing":
        return f"Add the required `{leaf}` key."
    if kind == "extra_forbidden":
        return f"Remove `{leaf}`, or check its spelling."
    if kind in {"literal_error", "enum"}:
        expected = (error.get("ctx") or {}).get("expected")
        if expected:
            return f"Use one of: {expected}."
    return _GENERIC_FIX


def _message_for(error: ErrorDetails) -> str:
    """Drop Pydantic's "Value error, " prefix from messages our validators wrote."""
    message = error["msg"]
    if error["type"] == "value_error":
        return message.removeprefix(_VALUE_ERROR_PREFIX)
    return message


def map_validation_error(loaded: LoadedYaml, exc: ValidationError) -> list[LocatedError]:
    """Turn each Pydantic error into a located one.

    A missing key has no position of its own, so it points at its parent.
    """
    located: list[LocatedError] = []
    for error in exc.errors(include_url=False):
        path = _field_path(error["loc"])
        located.append(loaded.error(path, _message_for(error), _fix_for(error, path)))
    return located


def validate_model(
    loaded: LoadedYaml, model: type[ModelT], supported_versions: Collection[int]
) -> ModelT:
    """Check `version`, then validate the data against `model`.

    Raises ConfigError (exit 3) listing every problem found.
    """
    check_version(loaded, supported_versions)
    data: dict[str, Any] = loaded.data
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(map_validation_error(loaded, exc)) from exc
