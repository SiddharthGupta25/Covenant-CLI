"""Turn a selected case into the concrete runs `vow trial run` performs (VL-18).

A plain case is one run. A `for_each` case is one run per dataset row, with the
row's values put into the `input` template. Reads files only.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from covenance.core.located_error import ConfigError
from covenance.services.datasets import fill, load_rows, missing_value_errors
from covenance.services.trial_select import ProjectCase


@dataclass(frozen=True)
class CaseRun:
    """One run of a case: what to say and the name its trace is saved under."""

    case: ProjectCase
    run_id: str
    """The case id, or `<case-id>--<row>` (row counted from 1) for a dataset row."""
    messages: tuple[str, ...]
    """User messages in order; one for `input`, several for `turns`."""


def expand_case(case: ProjectCase, root: Path) -> list[CaseRun]:
    """The runs for `case`. Raises `ConfigError` (exit 3) for a bad dataset or template."""
    model = case.model
    if model.for_each is None:
        messages = (model.input,) if model.input is not None else tuple(t.user for t in model.turns)
        return [CaseRun(case, model.id, messages)]
    template = model.input or ""  # the schema guarantees `input` with `for_each`
    rows = load_rows(case.source, model.for_each, root)
    problems = missing_value_errors(case.source, model.for_each, template, rows)
    if problems:
        raise ConfigError(problems)
    return [
        CaseRun(case, f"{model.id}--{number}", (fill(template, row),))
        for number, row in enumerate(rows, start=1)
    ]
