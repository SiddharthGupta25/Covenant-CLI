"""Stable identifiers shared by promises, cases and other named things."""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import AfterValidator, Field
from pydantic_core import PydanticCustomError

ID_PATTERN = r"^[a-z0-9][a-z0-9-]*$"
_ID = re.compile(ID_PATTERN)
_ID_FIX = "Use lowercase letters, digits and hyphens, starting with a letter or digit."


def _check_id(value: str) -> str:
    if not _ID.fullmatch(value):
        raise PydanticCustomError(
            "stable_id",
            "An id must be lowercase words joined by hyphens.",
            {"fix": _ID_FIX},
        )
    return value


StableId = Annotated[
    str,
    AfterValidator(_check_id),
    Field(json_schema_extra={"pattern": ID_PATTERN}),
]
