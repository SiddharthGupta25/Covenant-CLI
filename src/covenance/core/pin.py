"""`pin.yaml`: what a pinned run was and how it went (VL-60, VL-61).

A pin is a folder holding this file beside the traces and verdicts of the run it
was made from. It is written once and never changed.
"""

from __future__ import annotations

from typing import Annotated, Self

from pydantic import AfterValidator, AwareDatetime, Field, model_validator
from pydantic_core import PydanticCustomError

from covenance.core.fingerprint import Fingerprints
from covenance.core.identifiers import ID_PATTERN, StableId
from covenance.core.levels import ANSWERS, CONTROLLED
from covenance.core.project_schema import Versions
from covenance.core.schema_base import CovenanceModel

PIN_VERSION = 1

# Windows cannot create folders with these names, so no OS accepts them.
_RESERVED = frozenset(
    ["con", "prn", "aux", "nul"] + [f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10)]
)


def _not_reserved(value: str) -> str:
    if value in _RESERVED:
        raise PydanticCustomError(
            "reserved_name",
            "This name is reserved by Windows.",
            {"fix": "Choose another name."},
        )
    return value


PinName = Annotated[StableId, AfterValidator(_not_reserved)]
CaseRunId = Annotated[str, Field(pattern=ID_PATTERN)]
Count = Annotated[int, Field(ge=0)]


class PinResults(CovenanceModel):
    """Totals of the pinned run: case runs, and verdicts by status."""

    cases: Count
    kept: Count
    broken: Count
    undecided: Count


class Pin(CovenanceModel):
    """The whole `pin.yaml` file."""

    version: int = PIN_VERSION
    name: PinName
    created: AwareDatetime
    note: str = ""
    run_id: Annotated[str, Field(min_length=1)]
    """The `vow trial run` this pin was made from."""
    versions: Versions
    fingerprints: Fingerprints
    connection_level: Annotated[int, Field(ge=ANSWERS, le=CONTROLLED)]
    """The lowest level any of the case runs reached."""
    results: PinResults
    case_runs: Annotated[list[CaseRunId], Field(min_length=1)]
    """The stored runs; each has `<id>.yaml` and `<id>.verdicts.yaml` in the pin."""

    @model_validator(mode="after")
    def _counts_match(self) -> Self:
        if self.results.cases != len(self.case_runs):
            raise ValueError("results.cases must equal the number of case_runs")
        return self
