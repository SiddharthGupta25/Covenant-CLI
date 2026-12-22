"""Forget the modules a run imported, without reloading installed libraries (#55).

Project code is unloaded so its module-level state does not reach the next run.
The standard library and installed packages stay loaded: some compiled
extensions, `numpy` among them, cannot be initialised twice in one process.
"""

from __future__ import annotations

import sys
import sysconfig
from collections.abc import Collection, Iterable
from pathlib import Path
from types import ModuleType

# Folders pip and Linux distributions install third-party packages into. Matched
# by name, so a virtual environment inside the project folder counts too.
_PACKAGE_FOLDERS = frozenset({"site-packages", "dist-packages"})


def _standard_library() -> tuple[Path, ...]:
    """Where the standard library lives. Windows keeps its extensions in `DLLs`."""
    folders = [sysconfig.get_path("stdlib"), sysconfig.get_path("platstdlib")]
    folders.append(str(Path(sys.base_exec_prefix) / "DLLs"))
    return tuple(Path(folder).resolve() for folder in folders)


def _is_installed(location: str, standard_library: tuple[Path, ...]) -> bool:
    path = Path(location).resolve()
    return not _PACKAGE_FOLDERS.isdisjoint(path.parts) or any(
        path.is_relative_to(folder) for folder in standard_library
    )


def _namespace(module: ModuleType) -> dict[str, object]:
    """The module's globals, read without setting off a lazy module's import."""
    try:
        return object.__getattribute__(module, "__dict__")  # type: ignore[no-any-return]
    except AttributeError:
        return {}


def _locations(module: ModuleType) -> list[str]:
    """The file of a module, or the folders of a namespace package; else empty."""
    namespace = _namespace(module)
    file = namespace.get("__file__")
    if isinstance(file, str):
        return [file]
    folders = namespace.get("__path__")
    if not isinstance(folders, Iterable):
        return []
    return [folder for folder in folders if isinstance(folder, str)]


def _modules_to_unload(added: Collection[str], reload_packages: Collection[str]) -> set[str]:
    standard_library = _standard_library()
    unload: set[str] = set()
    for name in sorted(added):  # parents before their children
        module = sys.modules.get(name)
        parent, _, _ = name.rpartition(".")
        locations = [] if module is None else _locations(module)
        if name.partition(".")[0] in reload_packages:
            unload.add(name)
        elif locations:
            # A namespace package stays while any part of it is installed.
            if not any(_is_installed(place, standard_library) for place in locations):
                unload.add(name)
        elif parent in unload:  # built in code, with no file of its own
            unload.add(name)
    return unload


def unload_modules(added: Collection[str], reload_packages: Collection[str]) -> None:
    """Remove from `sys.modules` those of `added` that the next run must import again.

    That is every module outside the standard library and installed packages,
    plus every module of a top-level package named in `reload_packages`. Call it
    while `sys.path` is still the run's: namespace packages search it.
    """
    unload = _modules_to_unload(added, reload_packages)
    removed = {name: sys.modules.pop(name, None) for name in unload}
    for name, module in removed.items():
        parent_name, _, child = name.rpartition(".")
        parent = sys.modules.get(parent_name)
        # A parent that stays must not hand out the old module through its attribute.
        if parent is not None and _namespace(parent).get(child) is module:
            delattr(parent, child)
