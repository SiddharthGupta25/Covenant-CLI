"""Unit tests for the safe YAML loader."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.yaml_loader import format_field, load_yaml_file, load_yaml_text

FILE = "charter.yaml"


def _errors(text: str) -> tuple[LocatedError, ...]:
    with pytest.raises(ConfigError) as info:
        load_yaml_text(text, FILE)
    return info.value.errors


def test_load_yaml_text_valid_mapping_returns_data() -> None:
    loaded = load_yaml_text("version: 1\nname: demo\n", FILE)

    assert loaded.data == {"version": 1, "name": "demo"}
    assert loaded.file == FILE


def test_load_yaml_text_records_one_based_positions() -> None:
    text = "version: 1\npromises:\n  - id: a\n  - id: b\n    kind: maybe\n"

    loaded = load_yaml_text(text, FILE)

    assert loaded.positions[("version",)] == (1, 1)
    assert loaded.positions[("promises", 1, "kind")] == (5, 5)


def test_load_yaml_text_allows_anchor_alias_and_merge_key() -> None:
    text = "base: &b {x: 1}\nuse:\n  <<: *b\n  y: 2\nts: 2026-01-01\n"

    loaded = load_yaml_text(text, FILE)

    assert loaded.data["use"] == {"x": 1, "y": 2}


@pytest.mark.parametrize(
    "text",
    [
        "a: !!python/object:os.system 'ls'\n",
        "a: !!python/name:os.system\n",
        "a: !custom value\n",
        "a: [1, !!binary aGk=]\n",
    ],
)
def test_load_yaml_text_unsupported_tag_is_rejected_with_line(text: str) -> None:
    errors = _errors(text)

    assert "not allowed" in errors[0].message
    assert errors[0].file == FILE
    assert errors[0].line == 1
    assert errors[0].fix


def test_load_yaml_text_tag_on_later_line_reports_that_line_and_field() -> None:
    errors = _errors("version: 1\nitems:\n  - ok\n  - !!python/object:x.Y {}\n")

    assert (errors[0].line, errors[0].field) == (4, "items[1]")


def test_load_yaml_text_syntax_error_reports_line() -> None:
    errors = _errors("version: 1\nitems: [1, 2\nname: x\n")

    assert len(errors) == 1
    assert errors[0].message.startswith("invalid YAML")
    assert errors[0].line == 3
    assert errors[0].fix


@pytest.mark.parametrize("text", ["", "   \n", "# only a comment\n"])
def test_load_yaml_text_empty_file_is_rejected(text: str) -> None:
    errors = _errors(text)

    assert errors[0].message == "file is empty"
    assert "version" in errors[0].fix


@pytest.mark.parametrize("text", ["- a\n- b\n", "just text\n", "42\n"])
def test_load_yaml_text_non_mapping_root_is_rejected(text: str) -> None:
    errors = _errors(text)

    assert "mapping" in errors[0].message
    assert errors[0].line == 1


def test_load_yaml_text_duplicate_key_reports_both_lines() -> None:
    errors = _errors("version: 1\nname: a\nname: b\n")

    assert errors[0].line == 3
    assert errors[0].field == "name"
    assert "line 2" in errors[0].message


def test_load_yaml_text_duplicate_key_in_nested_mapping_is_found() -> None:
    errors = _errors("a:\n  - k: 1\n    k: 2\n")

    assert errors[0].field == "a[0].k"


def test_load_yaml_text_reports_every_problem_at_once() -> None:
    errors = _errors("a: !x 1\nb: 1\nb: 2\n")

    assert len(errors) == 2


def test_load_yaml_text_non_scalar_key_is_rejected() -> None:
    errors = _errors("? [1, 2]\n: v\n")

    assert "plain scalars" in errors[0].message


def test_locate_unknown_path_falls_back_to_nearest_ancestor() -> None:
    loaded = load_yaml_text("a:\n  b: 1\n", FILE)

    assert loaded.locate(("a", "b", "missing")) == (2, 3)
    assert loaded.locate(("zzz",)) == (1, 1)


def test_error_builds_located_error_with_field_and_fix() -> None:
    loaded = load_yaml_text("a:\n  b: 1\n", FILE)

    error = loaded.error(("a", "b"), "bad", "fix it")

    assert (error.line, error.column, error.field, error.fix) == (2, 3, "a.b", "fix it")


def test_error_for_missing_field_falls_back_to_document_start() -> None:
    loaded = load_yaml_text("a: 1\n", FILE)

    error = loaded.error(("nope",), "missing")

    assert (error.line, error.column) == (1, 1)
    assert error.field == "nope"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ((), ""),
        (("a",), "a"),
        (("promises", 1, "kind"), "promises[1].kind"),
        (("a", "b", 0, 2), "a.b[0][2]"),
    ],
)
def test_format_field_renders_dotted_and_indexed_paths(
    path: tuple[str | int, ...], expected: str
) -> None:
    assert format_field(path) == expected


def test_load_yaml_file_reads_utf8_file(tmp_path: Path) -> None:
    path = tmp_path / "vow.yaml"
    path.write_text("version: 1\nname: café\n", encoding="utf-8")

    loaded = load_yaml_file(path, "vow.yaml")

    assert loaded.data["name"] == "café"
    assert loaded.file == "vow.yaml"


def test_load_yaml_file_missing_file_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="file not found"):
        load_yaml_file(tmp_path / "nope.yaml", "nope.yaml")


def test_load_yaml_file_invalid_utf8_raises_config_error(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_bytes(b"version: \xff\xfe\n")

    with pytest.raises(ConfigError, match="cannot read file"):
        load_yaml_file(path, "bad.yaml")


def test_load_yaml_file_directory_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read file"):
        load_yaml_file(tmp_path, "dir")


@pytest.mark.parametrize(
    "text",
    ["a: &x [*x]\n", "a: &x {k: *x}\n", "a: &x\n  b: [*x]\n", "a: &x {<<: *x}\n"],
)
def test_load_yaml_text_recursive_alias_is_rejected(text: str) -> None:
    errors = _errors(text)

    assert "recursive alias" in errors[0].message
    assert errors[0].line == 1


def test_load_yaml_text_billion_laughs_is_rejected_quickly() -> None:
    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x]"]
    lines += [f"a{i}: &a{i} [*a{i - 1}, *a{i - 1}, *a{i - 1}, *a{i - 1}]" for i in range(1, 40)]

    errors = _errors("\n".join(lines) + "\n")

    assert "alias to a list or mapping" in errors[0].message


def test_load_yaml_text_alias_to_scalar_is_allowed() -> None:
    loaded = load_yaml_text("a: &s hello\nb: *s\n", FILE)

    assert loaded.data == {"a": "hello", "b": "hello"}


def test_load_yaml_text_merge_list_of_anchors_is_allowed() -> None:
    text = "a: &a {x: 1}\nb: &b {y: 2}\nc:\n  <<: [*a, *b]\n  z: 3\n"

    loaded = load_yaml_text(text, FILE)

    assert loaded.data["c"] == {"x": 1, "y": 2, "z": 3}


def test_load_yaml_text_very_deep_nesting_raises_config_error() -> None:
    errors = _errors("[" * 5000 + "]" * 5000 + "\n")

    assert errors[0].message == "YAML is nested too deeply"


def _merge_chain(depth: int, fan: int = 10) -> str:
    lines = ["m0: &m0 {k: 1}"]
    for i in range(1, depth + 1):
        sources = ", ".join([f"*m{i - 1}"] * fan)
        lines.append(f"m{i}: &m{i}\n  <<: [{sources}]")
    return "\n".join(lines) + "\n"


def test_load_yaml_text_merge_bomb_is_rejected_quickly() -> None:
    errors = _errors(_merge_chain(depth=30))

    assert "merges expand to" in errors[0].message
    assert "limit 10000" in errors[0].message


def test_load_yaml_text_modest_merge_chain_is_allowed() -> None:
    loaded = load_yaml_text(_merge_chain(depth=3), FILE)

    assert loaded.data["m3"] == {"k": 1}


def test_load_yaml_text_explicitly_tagged_merge_key_counts_toward_cap() -> None:
    text = _merge_chain(depth=30).replace("<<:", "!!merge x:")

    errors = _errors(text)

    assert "merges expand to" in errors[0].message


def test_load_yaml_text_quoted_merge_text_is_an_ordinary_key() -> None:
    loaded = load_yaml_text('a: &a {x: 1}\nb:\n  "<<": 5\n', FILE)

    assert loaded.data["b"] == {"<<": 5}
