"""The verdicts of one case run as stored next to its trace (VL-69).

The file repeats each promise's `kind`, so the gate and stamp can weigh
`should` against required promises without reloading the charter, and it stays
readable if the charter later changes.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Self

from pydantic import Field, model_validator

from covenance.core.charter_schema import PromiseKind
from covenance.core.levels import ANSWERS, CONTROLLED
from covenance.core.schema_base import CovenanceModel
from covenance.core.verdict import Verdict

VERDICTS_VERSION = 1


class RecordedVerdict(Verdict):
    """A verdict plus the kind of the promise it judges."""

    kind: PromiseKind


class VerdictsFile(CovenanceModel):
    """`<case-run-id>.verdicts.yaml`: every verdict of one run and the level it reached."""

    version: int = VERDICTS_VERSION
    run_id: Annotated[str, Field(min_length=1)]
    case: Annotated[str, Field(min_length=1)]
    connection_level: Annotated[int, Field(ge=ANSWERS, le=CONTROLLED)]
    verdicts: list[RecordedVerdict]

    @model_validator(mode="after")
    def _verdicts_belong_to_the_case(self) -> Self:
        stray = sorted({v.case for v in self.verdicts if v.case != self.case})
        if stray:
            raise ValueError(
                f"verdicts for another case: {', '.join(stray)} (file case: {self.case})"
            )
        return self

    @classmethod
    def of(
        cls,
        *,
        run_id: str,
        case: str,
        connection_level: int,
        verdicts: Sequence[Verdict],
        kinds: Mapping[str, PromiseKind],
    ) -> Self:
        """Build the file from verdicts and the kind of each promise (by promise id).

        Raises `ValueError` if a verdict's promise has no kind.
        """
        recorded: list[RecordedVerdict] = []
        for verdict in verdicts:
            kind = kinds.get(verdict.promise)
            if kind is None:
                raise ValueError(f"No kind known for promise '{verdict.promise}'.")
            recorded.append(RecordedVerdict.model_validate({**verdict.model_dump(), "kind": kind}))
        return cls(run_id=run_id, case=case, connection_level=connection_level, verdicts=recorded)
