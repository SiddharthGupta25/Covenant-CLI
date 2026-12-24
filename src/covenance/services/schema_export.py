"""Export the JSON Schemas for every file type (VL-11).

The schemas are generated from the Pydantic models, committed under
`covenance/schemas/` and shipped in the package so editors can offer
completion. A test fails when a committed file drifts from its model;
regenerate with `uv run python -m covenance.services.schema_export`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from covenance.core.case_schema import Case
from covenance.core.charter_schema import Charter
from covenance.core.dataset_schema import Dataset
from covenance.core.gate_schema import Gate, list_parameters_in_schema
from covenance.core.pin import Pin
from covenance.core.project_schema import ProjectConfig
from covenance.core.verdicts_file import VerdictsFile
from covenance.services.trial_store import TraceFile

DIALECT = "https://json-schema.org/draft/2020-12/schema"
SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"

# File kind -> model, in the order they are listed and written.
FILE_TYPES: dict[str, type[BaseModel]] = {
    "vow": ProjectConfig,
    "charter": Charter,
    "case": Case,
    "gate": Gate,
    "trace": TraceFile,
    "verdicts": VerdictsFile,
    "pin": Pin,
    "dataset": Dataset,
}


# Extra steps applied to a generated schema, for things Pydantic cannot express.
_COMPLETERS: dict[str, Callable[[dict[str, Any]], None]] = {"gate": list_parameters_in_schema}


def schema_filename(name: str) -> str:
    """The packaged file name for a file kind, e.g. `charter.schema.json`."""
    return f"{name}.schema.json"


def render_schema(name: str) -> str:
    """The JSON Schema for one file kind as stable, sorted, indented text."""
    model = FILE_TYPES.get(name)
    if model is None:
        raise ValueError(f"Unknown file type {name!r}. Use one of: {', '.join(FILE_TYPES)}.")
    schema = {"$schema": DIALECT, **model.model_json_schema()}
    if (complete := _COMPLETERS.get(name)) is not None:
        complete(schema)
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_schemas(directory: Path) -> list[Path]:
    """Write every schema into `directory` (created if missing); return the paths."""
    directory.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name in FILE_TYPES:
        path = directory / schema_filename(name)
        path.write_text(render_schema(name), encoding="utf-8")
        written.append(path)
    return written


def main() -> None:
    """Regenerate the packaged schemas in place."""
    for path in write_schemas(SCHEMA_DIR):
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
