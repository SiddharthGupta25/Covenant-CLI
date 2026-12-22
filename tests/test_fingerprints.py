"""Fingerprints of what a run judged (VL-60)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from covenant.core.charter_schema import Charter
from covenant.core.fingerprint import Fingerprints, fingerprint
from covenant.core.validation import validate_model
from covenant.core.yaml_loader import load_yaml_file
from covenant.services.check_files import resolve_schema_files
from covenant.services.fingerprints import project_fingerprints
from covenant.services.trial_select import load_cases

_CONFIG = """\
version: 1
agent: {adapter: python, target: app:run}
tools:
  refund: {changes_state: true}
"""
_CHARTER = """\
version: 1
agent: helper
promises:
  - id: shaped
    kind: must
    text: Replies with an object.
    check: {type: json_schema, schema_file: reply.json}
"""
_CASE = """\
version: 1
id: first
tests: [shaped]
input: Hello {name}
for_each: rows.yaml
"""
_ROWS = "version: 1\nrows:\n  - {name: Ana}\n"


def _write(root: Path, name: str, text: str, newline: str = "\n") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline=newline)


def _project(root: Path, newline: str = "\n") -> Path:
    _write(root, "vow.yaml", _CONFIG, newline)
    _write(root, "charter.yaml", _CHARTER, newline)
    _write(root, "reply.json", '{"type": "object"}', newline)
    _write(root, "cases/first.yaml", _CASE, newline)
    _write(root, "rows.yaml", _ROWS, newline)
    return root


def _fingerprints(root: Path) -> Fingerprints:
    config = load_yaml_file(root / "vow.yaml")
    source = load_yaml_file(root / "charter.yaml")
    charter = resolve_schema_files(validate_model(source, Charter, {1}), root)
    return project_fingerprints(root, config, source, charter, load_cases(root))


def _changed(before: Fingerprints, after: Fingerprints) -> set[str]:
    parts = {
        "charter": before.charter != after.charter,
        "cases": before.cases != after.cases,
        "tools": before.tools != after.tools,
    }
    return {name for name, differs in parts.items() if differs}


def test_fingerprint_key_order_is_ignored() -> None:
    assert fingerprint({"a": 1, "b": [2]}) == fingerprint({"b": [2], "a": 1})


@pytest.mark.parametrize(
    ("first", "second"),
    [([1, 2], [2, 1]), (1, "1"), (True, 1), ({"a": None}, {}), ("é", "e")],
)
def test_fingerprint_different_content_differs(first: object, second: object) -> None:
    assert fingerprint(first) != fingerprint(second)


def test_fingerprint_accepts_yaml_dates_and_non_string_keys() -> None:
    result = fingerprint({1: date(2026, 1, 1), "b": 2})

    assert result.startswith("sha256:")
    assert len(result) == len("sha256:") + 64


def test_project_fingerprints_line_endings_comments_and_order_are_ignored(
    tmp_path: Path,
) -> None:
    unix = _project(tmp_path / "unix")
    windows = _project(tmp_path / "windows", newline="\r\n")
    _write(
        windows,
        "vow.yaml",
        "# note\ntools:\n  refund: {changes_state: true}\n"
        "agent: {target: app:run, adapter: python}\nversion: 1\n",
    )

    assert _fingerprints(unix) == _fingerprints(windows)


@pytest.mark.parametrize(
    ("name", "text", "part"),
    [
        ("charter.yaml", _CHARTER.replace("an object", "JSON"), "charter"),
        ("reply.json", '{"type": "array"}', "charter"),
        ("cases/first.yaml", _CASE.replace("Hello", "Hi"), "cases"),
        ("rows.yaml", _ROWS.replace("Ana", "Ben"), "cases"),
        ("vow.yaml", _CONFIG.replace("true", "false"), "tools"),
    ],
)
def test_project_fingerprints_edit_changes_only_its_part(
    tmp_path: Path, name: str, text: str, part: str
) -> None:
    root = _project(tmp_path)
    before = _fingerprints(root)

    _write(root, name, text)

    assert _changed(before, _fingerprints(root)) == {part}


def test_project_fingerprints_missing_dataset_does_not_fail(tmp_path: Path) -> None:
    root = _project(tmp_path)
    before = _fingerprints(root)
    (root / "rows.yaml").unlink()

    after = _fingerprints(root)

    assert after.cases["first"] != before.cases["first"]
