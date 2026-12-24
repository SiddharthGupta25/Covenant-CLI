"""Schema for a `for_each` dataset: rows that fill a case's `input` template (VL-18).

Each row maps placeholder names to plain values.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, ValidationError, ValidatorFunctionWrapHandler, WrapValidator
from pydantic_core import PydanticCustomError

from covenance.core.schema_base import CovenanceModel


def _one_error(value: object, handler: ValidatorFunctionWrapHandler) -> object:
    """Report a non-scalar once, not once for every type it failed to be."""
    try:
        return handler(value)
    except ValidationError:
        raise PydanticCustomError(
            "not_scalar",
            "value must be text, a number or true/false",
            {"fix": "Write a single value, without a list, mapping or empty entry."},
        ) from None


Scalar = Annotated[str | int | float | bool, WrapValidator(_one_error)]


class Dataset(CovenanceModel):
    """The whole dataset file."""

    version: int
    rows: Annotated[list[dict[str, Scalar]], Field(min_length=1)]
