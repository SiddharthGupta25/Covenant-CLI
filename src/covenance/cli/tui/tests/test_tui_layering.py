"""Architecture rule: the inner layers never depend on the TUI or on Textual."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import covenance

_PACKAGE = Path(covenance.__file__).parent
_INNER_FILES = sorted(
    path for layer in ("core", "services", "adapters") for path in (_PACKAGE / layer).rglob("*.py")
)
_FORBIDDEN = ("textual", "covenance.cli")


@pytest.mark.parametrize("path", _INNER_FILES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_inner_module_imports_neither_textual_nor_the_cli(path: Path) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)

    offenders = [name for name in imported if name.startswith(_FORBIDDEN)]

    assert offenders == []
