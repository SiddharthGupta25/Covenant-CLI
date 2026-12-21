"""Run project code without letting it leave traces in this process."""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def isolated_process_state(project_dir: Path) -> Iterator[None]:
    """Run inside `project_dir`, then put cwd, environment, path and modules back.

    The state is process-wide, so two of these must not overlap.
    """
    cwd = Path.cwd()
    environ = dict(os.environ)
    path = list(sys.path)
    modules = set(sys.modules)
    sys.path.insert(0, str(project_dir))
    os.chdir(project_dir)
    try:
        # A module written after an earlier import would otherwise be missed.
        importlib.invalidate_caches()
        yield
    finally:
        os.chdir(cwd)
        os.environ.clear()
        os.environ.update(environ)
        sys.path[:] = path
        for name in set(sys.modules) - modules:
            del sys.modules[name]
        importlib.invalidate_caches()
