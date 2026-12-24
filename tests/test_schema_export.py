"""Unit tests for JSON Schema export and the packaged schema files (VL-11)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from covenance.core.gate_schema import PARAMETERS
from covenance.core.secrets import SECRET_REF_PATTERN
from covenance.services.schema_export import (
    FILE_TYPES,
    SCHEMA_DIR,
    main,
    render_schema,
    schema_filename,
    write_schemas,
)

_REGENERATE = "uv run python -m covenance.services.schema_export"


def _schema(name: str) -> dict[str, Any]:
    loaded = json.loads(render_schema(name))
    assert isinstance(loaded, dict)
    return loaded


def _def(schema: dict[str, Any], name: str) -> dict[str, Any]:
    found = schema["$defs"][name]
    assert isinstance(found, dict)
    return found


def test_file_types_cover_every_file_kind() -> None:
    assert list(FILE_TYPES) == [
        "vow",
        "charter",
        "case",
        "gate",
        "trace",
        "verdicts",
        "pin",
        "dataset",
    ]


@pytest.mark.parametrize("name", list(FILE_TYPES))
def test_render_schema_is_stable_formatted_json(name: str) -> None:
    text = render_schema(name)

    assert text == render_schema(name)
    assert text.endswith("}\n")
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


@pytest.mark.parametrize("name", list(FILE_TYPES))
def test_render_schema_declares_the_dialect_and_forbids_unknown_top_level_keys(name: str) -> None:
    schema = _schema(name)

    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert "version" in schema["properties"]


def test_render_schema_unknown_name_lists_the_known_ones() -> None:
    with pytest.raises(ValueError, match="vow, charter, case, gate"):
        render_schema("waivers")


def test_schema_filename_follows_the_convention() -> None:
    assert schema_filename("charter") == "charter.schema.json"


@pytest.mark.parametrize("name", list(FILE_TYPES))
def test_packaged_schema_matches_the_models(name: str) -> None:
    packaged = (SCHEMA_DIR / schema_filename(name)).read_text(encoding="utf-8")

    assert packaged == render_schema(name), f"Schema drift. Regenerate with: {_REGENERATE}"


def test_packaged_schema_folder_has_no_stray_files() -> None:
    present = {path.name for path in SCHEMA_DIR.iterdir() if path.suffix == ".json"}

    assert present == {schema_filename(name) for name in FILE_TYPES}


def test_vow_schema_secret_fields_carry_the_reference_pattern() -> None:
    schema = _schema("vow")

    judge_key = _def(schema, "JudgeConfig")["properties"]["api_key"]
    header_value = _def(schema, "AgentConfig")["properties"]["headers"]["additionalProperties"]
    assert SECRET_REF_PATTERN in json.dumps(judge_key)
    assert header_value["pattern"] == SECRET_REF_PATTERN


def test_charter_schema_restricts_kind_and_id() -> None:
    promise = _def(_schema("charter"), "Promise")

    assert promise["properties"]["kind"]["enum"] == ["must", "must_never", "should"]
    assert "pattern" in promise["properties"]["id"]
    assert set(promise["required"]) == {"id", "kind", "text", "check"}


def test_case_schema_restricts_ids_and_tests() -> None:
    schema = _schema("case")

    assert "pattern" in schema["properties"]["id"]
    assert "pattern" in schema["properties"]["tests"]["items"]
    assert schema["properties"]["tests"]["minItems"] == 1


def test_gate_schema_lists_every_parameter_for_completion() -> None:
    parameters = _schema("gate")["properties"]["parameters"]

    assert list(parameters["properties"]) == sorted(PARAMETERS)
    assert parameters["additionalProperties"] is False
    assert all(entry == {"$ref": "#/$defs/GateRule"} for entry in parameters["properties"].values())


def test_dataset_schema_requires_non_empty_rows_of_scalar_values() -> None:
    schema = _schema("dataset")
    rows = schema["properties"]["rows"]

    assert set(schema["required"]) == {"version", "rows"}
    assert rows["minItems"] == 1
    values = rows["items"]["additionalProperties"]["anyOf"]
    assert {value["type"] for value in values} == {"string", "integer", "number", "boolean"}


def test_write_schemas_writes_one_file_per_type_and_is_idempotent(tmp_path: Path) -> None:
    first = write_schemas(tmp_path)
    contents = {path.name: path.read_text(encoding="utf-8") for path in first}
    second = write_schemas(tmp_path)

    assert {path.name for path in first} == {schema_filename(name) for name in FILE_TYPES}
    assert second == first
    assert {path.name: path.read_text(encoding="utf-8") for path in second} == contents


def test_write_schemas_creates_a_missing_directory(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b"

    write_schemas(target)

    assert (target / "vow.schema.json").is_file()


def test_main_regenerates_the_packaged_schemas_in_place(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("covenance.services.schema_export.SCHEMA_DIR", tmp_path)

    main()

    assert (tmp_path / "gate.schema.json").read_text(encoding="utf-8") == render_schema("gate")


@pytest.mark.parametrize("name", ["trace", "verdicts", "pin"])
def test_render_schema_tool_written_files_are_exported(name: str) -> None:
    assert (SCHEMA_DIR / schema_filename(name)).is_file()
