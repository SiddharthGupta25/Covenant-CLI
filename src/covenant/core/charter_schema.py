"""Schema for `charter.yaml`, the promises an agent makes (VL-13, VL-14).

A check is `{type: ..., <parameters>}`. Which check types exist is decided by
the check plugins, so this schema only requires `type` and keeps the other
keys as parameters for the plugin to validate later.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, field_validator
from pydantic_core import InitErrorDetails, PydanticCustomError, ValidationError

from covenant.core.schema_base import CovenantModel

_ID = re.compile(r"[a-z0-9][a-z0-9-]*")
_ID_FIX = "Use lowercase letters, digits and hyphens, starting with a letter or digit."

PromiseKind = Literal["must", "must_never", "should"]


class CheckSpec(CovenantModel):
    """One check: its `type` plus whatever parameters that type takes."""

    model_config = ConfigDict(extra="allow")

    type: Annotated[str, Field(min_length=1)]

    @property
    def params(self) -> dict[str, Any]:
        """Every key other than `type`, untouched."""
        return dict(self.model_extra or {})


class Promise(CovenantModel):
    """A promise with a stable ID, a kind and the check that decides it."""

    id: str
    kind: PromiseKind
    text: Annotated[str, Field(min_length=1)]
    check: CheckSpec

    @field_validator("id")
    @classmethod
    def _stable_id(cls, value: str) -> str:
        if not _ID.fullmatch(value):
            raise PydanticCustomError(
                "promise_id",
                "Promise id must be lowercase words joined by hyphens.",
                {"fix": _ID_FIX},
            )
        return value


class Charter(CovenantModel):
    """The whole `charter.yaml` file."""

    version: int
    agent: Annotated[str, Field(min_length=1)]
    promises: Annotated[list[Promise], Field(min_length=1)]

    @field_validator("promises")
    @classmethod
    def _unique_ids(cls, promises: list[Promise]) -> list[Promise]:
        first_seen: dict[str, int] = {}
        problems: list[InitErrorDetails] = []
        for index, promise in enumerate(promises):
            if promise.id not in first_seen:
                first_seen[promise.id] = index
                continue
            error = PydanticCustomError(
                "duplicate_promise_id",
                "Duplicate promise id '{id}' (first used at promises[{first}]).",
                {
                    "id": promise.id,
                    "first": first_seen[promise.id],
                    "fix": "Give each promise a unique id.",
                },
            )
            problems.append(InitErrorDetails(type=error, loc=(index, "id"), input=promise.id))
        if problems:
            raise ValidationError.from_exception_data("Charter", problems)
        return promises
