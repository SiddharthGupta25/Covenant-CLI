"""The command that reruns an explained case run (VL-92).

A `for_each` row is stored as `<case-id>--<n>`, and `--case` takes the case id,
so rerunning one row reruns them all. The stored files do not say whether a name
is a row, so a case whose own id ends in `--<digits>` is read as one.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from pathlib import Path

_ROW = re.compile(r"(?P<case>.+)--[0-9]+")
_NEEDS_NO_QUOTES = re.compile(r"[A-Za-z0-9_./\\:-]+")
_EXPANDS_IN_DOUBLE_QUOTES = frozenset('$`"')


@dataclass(frozen=True)
class Rerun:
    """A `vow trial run` command; `every_row` is true when it reruns a whole `for_each` case."""

    command: str
    every_row: bool


def _quote(text: str) -> str:
    """`text` as one argument, readable by bash, zsh and PowerShell."""
    if _NEEDS_NO_QUOTES.fullmatch(text):
        return text
    if _EXPANDS_IN_DOUBLE_QUOTES.isdisjoint(text):
        return f'"{text}"'
    return shlex.quote(text)


def rerun_command(project_dir: Path, case_run: str) -> Rerun:
    """The command for `case_run`. `project_dir` is left out when it is the current folder."""
    row = _ROW.fullmatch(case_run)
    case_id = case_run if row is None else row["case"]
    path = [] if project_dir == Path() else [_quote(str(project_dir))]
    command = " ".join(["vow", "trial", "run", *path, "--case", case_id])
    return Rerun(command=command, every_row=row is not None)
