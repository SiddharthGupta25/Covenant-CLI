"""Schema for a `for_each` dataset: rows that fill a case's `input` template (VL-18).

Each row maps placeholder names to plain values. Not exported as a JSON schema
yet; it joins the exported set when `vow draft lint` starts reading datasets.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from covenant.core.schema_base import CovenantModel

Scalar = str | int | float | bool


class Dataset(CovenantModel):
    """The whole dataset file."""

    version: int
    rows: Annotated[list[dict[str, Scalar]], Field(min_length=1)]
