"""Tests for reading a CSV `for_each` dataset (#67)."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.core.located_error import ConfigError, LocatedError
from covenance.services.csv_rows import load_csv_rows


def _load(tmp_path: Path, content: bytes) -> list[dict[str, object]]:
    path = tmp_path / "d.csv"
    path.write_bytes(content)
    return [dict(row) for row in load_csv_rows(path, "data/d.csv")]


def _errors(tmp_path: Path, content: bytes) -> tuple[LocatedError, ...]:
    with pytest.raises(ConfigError) as caught:
        _load(tmp_path, content)
    return caught.value.errors


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"], ids=["plain", "bom"])
def test_load_csv_rows_gives_text_rows_in_file_order(
    tmp_path: Path, newline: str, bom: bytes
) -> None:
    text = newline.join(["origin,city,n", "Pune,Delhi,007", "Pune,Mumbai,true", ""])

    rows = _load(tmp_path, bom + text.encode("utf-8"))

    assert rows == [
        {"origin": "Pune", "city": "Delhi", "n": "007"},
        {"origin": "Pune", "city": "Mumbai", "n": "true"},
    ]


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_load_csv_rows_keeps_quoted_commas_quotes_and_line_breaks(
    tmp_path: Path, newline: str
) -> None:
    text = newline.join(["a,b", '"x, y","say ""hi"""', '"one', 'two",', ""])

    rows = _load(tmp_path, text.encode("utf-8"))

    assert rows == [{"a": "x, y", "b": 'say "hi"'}, {"a": "one\ntwo", "b": ""}]


@pytest.mark.parametrize("empty", [b"", b",", b",,,", b'"",""'])
def test_load_csv_rows_skips_rows_without_values(tmp_path: Path, empty: bytes) -> None:
    content = b"\n".join([empty, b"a,b", empty, b"1,", empty, b""])

    assert _load(tmp_path, content) == [{"a": "1", "b": ""}]


@pytest.mark.parametrize(
    ("content", "line", "message"),
    [
        (b"", None, "file is empty"),
        (b"\xef\xbb\xbf\n\n", None, "file is empty"),
        (b"a,b\n", 1, "no data rows"),
        (b"a,b\n,\n", 1, "no data rows"),
        (b"a,\n1,2\n", 1, "column 2 has no name"),
        (b"a,b,a\n1,2,3\n", 1, "duplicate column name `a`"),
        (b"a,b\n1\n", 2, "row 1 has 1 value, but the header has 2 columns"),
        (b"a,b\n1,2\n1,2,3\n", 3, "row 2 has 3 values, but the header has 2 columns"),
        (b'a\n"open\n', 2, "invalid CSV"),
        (b'a\n"x"y\n', 2, "invalid CSV"),
        (b"a\ncaf\xe9\n", None, "cannot read file"),
    ],
    ids=[
        "empty",
        "blank",
        "header-only",
        "only-empty-rows",
        "unnamed-column",
        "duplicate-column",
        "too-few",
        "too-many",
        "open-quote",
        "text-after-quote",
        "not-utf8",
    ],
)
def test_load_csv_rows_bad_file_is_located_error(
    tmp_path: Path, content: bytes, line: int | None, message: str
) -> None:
    (error,) = _errors(tmp_path, content)

    assert (error.file, error.line) == ("data/d.csv", line)
    assert message in error.message
    assert error.fix


def test_load_csv_rows_reports_every_bad_row_by_its_first_line(tmp_path: Path) -> None:
    errors = _errors(tmp_path, b'a,b\n"x\ny"\n1,2\n3\n')

    assert [(e.line, e.message.split(" has ")[0]) for e in errors] == [(2, "row 1"), (5, "row 3")]
