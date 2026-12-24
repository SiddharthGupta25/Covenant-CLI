"""Read a CSV `for_each` dataset. Reads files only.

The header row names the placeholders and every value is text. The delimiter is
a comma and the file is UTF-8, with or without a byte order mark. CRLF and LF
files read the same, also inside a quoted value. Blank lines and rows whose values
are all empty (such as `,,` from a spreadsheet export) are skipped.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from covenance.core.dataset_schema import Scalar
from covenance.core.located_error import ConfigError, LocatedError

Record = tuple[int, list[str]]
"""A record's first line (1-based) and its values."""


def load_csv_rows(path: Path, display_name: str) -> list[dict[str, Scalar]]:
    """The data rows of `path`, keyed by column name. Raises `ConfigError` (exit 3)."""
    records = _records(path, display_name)
    if not records:
        raise _error(display_name, None, "file is empty", "Add a header row and data rows.")
    (header_line, names), data = records[0], records[1:]
    _check_header(display_name, header_line, names)
    if not data:
        raise _error(
            display_name,
            header_line,
            "header has no data rows",
            "Add at least one row below the header.",
        )
    problems = [
        LocatedError(
            display_name,
            f"row {number} has {_count(len(values), 'value')}, "
            f"but the header has {_count(len(names), 'column')}",
            line=line,
            fix="Give every column a value, and quote values that contain a comma.",
        )
        for number, (line, values) in enumerate(data, start=1)
        if len(values) != len(names)
    ]
    if problems:
        raise ConfigError(problems)
    return [dict(zip(names, values, strict=True)) for _, values in data]


def _records(path: Path, display_name: str) -> list[Record]:
    """Every record with at least one value. Universal newlines turn CRLF into LF while reading."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise _error(
            display_name, None, f"cannot read file: {exc}", "Save the file as UTF-8 CSV."
        ) from exc
    reader = csv.reader(io.StringIO(text), strict=True)
    records: list[Record] = []
    start = 1
    try:
        for values in reader:
            if any(values):
                records.append((start, values))
            start = reader.line_num + 1
    except csv.Error as exc:
        raise _error(
            display_name,
            start,
            f"invalid CSV: {exc}",
            'Close every quoted value, and write a quote inside one as `""`.',
        ) from exc
    return records


def _check_header(display_name: str, line: int, names: list[str]) -> None:
    problems: list[LocatedError] = []
    seen: set[str] = set()
    for number, name in enumerate(names, start=1):
        if not name.strip():
            message = f"column {number} has no name"
        elif name in seen:
            message = f"duplicate column name `{name}`"
        else:
            seen.add(name)
            continue
        problems.append(
            LocatedError(
                display_name, message, line=line, fix="Give each column its own name in the header."
            )
        )
    if problems:
        raise ConfigError(problems)


def _error(display_name: str, line: int | None, message: str, fix: str) -> ConfigError:
    return ConfigError([LocatedError(display_name, message, line=line, fix=fix)])


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"
