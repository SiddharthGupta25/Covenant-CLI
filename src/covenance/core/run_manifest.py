"""The manifest of one `vow trial run`, stored as `run.yaml` in the run folder (VL-50).

It says whether the run finished. A run that was interrupted (Ctrl-C), or whose
process died before it could write the final manifest, stays `incomplete`, so
every report can say that cases are missing.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from covenance.core.fingerprint import Fingerprints
from covenance.core.project_schema import Versions
from covenance.core.schema_base import CovenanceModel

MANIFEST_VERSION = 1
RunStatus = Literal["complete", "incomplete"]


class RunManifest(CovenanceModel):
    """`run.yaml`: the run id, whether it finished, how many runs were planned and done,
    and what was judged (VL-60; absent in runs stored before pins existed)."""

    version: int = MANIFEST_VERSION
    run_id: Annotated[str, Field(min_length=1)]
    status: RunStatus
    runs_planned: Annotated[int, Field(ge=0)]
    runs_done: Annotated[int, Field(ge=0)]
    versions: Versions | None = None
    fingerprints: Fingerprints | None = None

    @model_validator(mode="after")
    def _done_within_planned(self) -> Self:
        if self.runs_done > self.runs_planned:
            raise ValueError("runs_done cannot exceed runs_planned")
        return self

    @property
    def incomplete(self) -> bool:
        """True when the run did not finish."""
        return self.status == "incomplete"
