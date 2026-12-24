"""Architecture rule: core must not depend on services, the CLI or plugins."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import covenance.core as core_package

_CORE_FILES = sorted(Path(core_package.__file__).parent.glob("*.py"))
_FORBIDDEN = ("covenance.services", "covenance.cli", "covenance.adapters")


@pytest.mark.parametrize("path", _CORE_FILES, ids=lambda p: p.name)
def test_core_module_imports_nothing_from_outer_layers(path: Path) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)

    offenders = [name for name in imported if name.startswith(_FORBIDDEN)]

    assert offenders == []
