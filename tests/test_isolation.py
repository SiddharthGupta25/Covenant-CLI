"""What is, and is not, reset between two cases run in one process (#55).

Installed packages are imitated by modules in a `site-packages` folder under
`tmp_path`, so these tests need nothing installed.
"""

from __future__ import annotations

import asyncio
import sys
import textwrap
import types
from collections.abc import Iterator
from pathlib import Path

import pytest

from covenance.adapters.isolation import isolated_process_state
from covenance.adapters.python_adapter import PythonAdapter
from covenance.core.trace import MessageStep

ONCE_ONLY = """
import sys

if getattr(sys, "_covenance_once_only", False):
    raise ImportError("cannot load module more than once per process")
sys._covenance_once_only = True
"""


@pytest.fixture(autouse=True)
def _forget_imports(tmp_path: Path) -> Iterator[None]:
    """Drop the modules a test leaves loaded on purpose, so the next test starts clean."""
    before = set(sys.modules)
    yield
    for name in set(sys.modules) - before:
        if name.startswith("iso55"):
            del sys.modules[name]
    if hasattr(sys, "_covenance_once_only"):
        del sys._covenance_once_only


def _write(root: Path, relative: str, source: str = "") -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(source), encoding="utf-8")


def _agent(root: Path, body: str, *extra_paths: Path) -> None:
    """Write `agent.py` whose imports also search `extra_paths`."""
    lines = ["import sys"]
    lines += [f"sys.path.append({str(path)!r})" for path in extra_paths]
    _write(root, "iso55_agent.py", "\n".join(lines) + "\n" + textwrap.dedent(body))


def _reply(root: Path) -> str:
    """Run the agent once in a new adapter, as each case does."""
    trace = asyncio.run(PythonAdapter("iso55_agent:run", root).run("hi"))
    assert trace.errors == []
    reply = trace.steps[-1]
    assert isinstance(reply, MessageStep)
    return reply.content


@pytest.mark.parametrize(
    "installed",
    ["site-packages", "dist-packages", ".venv/Lib/site-packages"],
)
def test_run_installed_module_refusing_reimport_loads_for_every_case(
    tmp_path: Path, installed: str
) -> None:
    packages = tmp_path / installed
    _write(packages, "iso55_once.py", ONCE_ONLY)
    _agent(tmp_path, "import iso55_once\ndef run(message):\n    return 'ok'\n", packages)

    assert [_reply(tmp_path), _reply(tmp_path)] == ["ok", "ok"]


@pytest.mark.parametrize("outside_project", [False, True], ids=["inside", "editable-src"])
def test_run_project_module_state_does_not_carry_over(
    tmp_path: Path, outside_project: bool
) -> None:
    project = tmp_path / "project"
    source = tmp_path / "src" if outside_project else project / "src"
    _write(source, "iso55_pkg/__init__.py")
    _write(source, "iso55_pkg/state.py", "calls = []\n")
    _agent(
        project,
        """
        from iso55_pkg import state

        def run(message):
            state.calls.append(1)
            return str(len(state.calls))
        """,
        source,
    )

    assert [_reply(project), _reply(project)] == ["1", "1"]


def test_run_project_namespace_package_is_reset(tmp_path: Path) -> None:
    _write(tmp_path, "iso55_ns/state.py", "calls = []\n")
    _agent(
        tmp_path,
        """
        from iso55_ns import state

        def run(message):
            state.calls.append(1)
            return str(len(state.calls))
        """,
    )

    assert [_reply(tmp_path), _reply(tmp_path)] == ["1", "1"]
    assert "iso55_ns" not in sys.modules


def test_isolation_project_portion_of_installed_namespace_is_reset(tmp_path: Path) -> None:
    packages, project = tmp_path / "site-packages", tmp_path / "project"
    _write(packages, "iso55_shared/installed.py")
    _write(project, "iso55_shared/local.py")

    with isolated_process_state(project):
        sys.path.append(str(packages))
        import iso55_shared.installed  # type: ignore[import-not-found]
        import iso55_shared.local  # type: ignore[import-not-found]  # noqa: F401

        namespace = sys.modules["iso55_shared"]

    assert sys.modules["iso55_shared"] is namespace
    assert "iso55_shared.installed" in sys.modules
    assert "iso55_shared.local" not in sys.modules
    assert not hasattr(namespace, "local")


def test_isolation_modules_without_a_file_follow_their_parent(tmp_path: Path) -> None:
    _write(tmp_path, "iso55_local.py")

    with isolated_process_state(tmp_path):
        import iso55_local  # type: ignore[import-not-found]  # noqa: F401

        sys.modules["iso55_local.made"] = types.ModuleType("iso55_local.made")
        sys.modules["iso55_synthetic"] = types.ModuleType("iso55_synthetic")

    assert "iso55_local" not in sys.modules
    assert "iso55_local.made" not in sys.modules
    assert "iso55_synthetic" in sys.modules


def test_isolation_standard_library_module_stays_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(sys.modules, "colorsys", raising=False)

    with isolated_process_state(tmp_path):
        import colorsys  # noqa: F401

    assert "colorsys" in sys.modules


DECLARING_PACKAGES = {
    "decorator": {
        "iso55_tools/__init__.py": "from iso55_tools.impl import lookup\n",
        "iso55_tools/impl.py": """
            from covenance import tool

            @tool(changes_state=False)
            def lookup() -> str:
                return "found"
        """,
    },
    "factory": {
        "iso55_factory.py": """
            from covenance import tool

            def make():
                def lookup() -> str:
                    return "found"

                return tool(changes_state=False)(lookup)
        """,
        "iso55_tools/__init__.py": """
            from iso55_factory import make

            lookup = make()
        """,
    },
}


@pytest.mark.parametrize("layout", DECLARING_PACKAGES)
def test_run_tool_in_installed_package_is_declared_for_every_case(
    tmp_path: Path, layout: str
) -> None:
    packages = tmp_path / "site-packages"
    for relative, source in DECLARING_PACKAGES[layout].items():
        _write(packages, relative, source)
    _agent(tmp_path, "import iso55_tools\ndef run(message):\n    return 'ok'\n", packages)
    adapters = [PythonAdapter("iso55_agent:run", tmp_path) for _ in range(2)]

    for adapter in adapters:
        asyncio.run(adapter.run("hi"))

    assert [[t.name for t in a.declared_tools] for a in adapters] == [["lookup"], ["lookup"]]
