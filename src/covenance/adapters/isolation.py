"""Run project code without letting it leave traces in this process."""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stdout, suppress
from pathlib import Path
from typing import TextIO

from covenance.adapters.module_reset import unload_modules
from covenance.adapters.recording import declaring_packages


def _flush(stream: TextIO | None) -> None:
    """Write out what is buffered. A stream that is missing or closed has nothing to keep."""
    if stream is not None:
        with suppress(OSError, ValueError):
            stream.flush()


@contextmanager
def _stdout_to_stderr() -> Iterator[None]:
    """Send everything written to stdout to stderr, so stdout holds only our results.

    `print` goes through `sys.stdout`; child processes, C extensions and
    `sys.__stdout__` write to file descriptor 1, so both are redirected.
    """
    _flush(sys.stdout)
    _flush(sys.__stdout__)
    saved: int | None = None
    try:
        saved = os.dup(1)
        os.dup2(2, 1)
    except OSError:  # no usable stdout or stderr descriptor: only `sys.stdout` moves
        pass
    try:
        with redirect_stdout(sys.stderr):
            yield
    finally:
        _flush(sys.__stdout__)  # while descriptor 1 still points at stderr
        if saved is not None:
            os.dup2(saved, 1)
            os.close(saved)


@contextmanager
def isolated_process_state(project_dir: Path) -> Iterator[None]:
    """Run inside `project_dir`, then put cwd, environment, path and modules back.

    Modules of the standard library and installed packages stay loaded, except
    packages that declare `@tool`s (see `module_reset`).
    What the code writes to stdout goes to stderr.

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
        with _stdout_to_stderr():
            yield
    finally:
        try:
            # First: it reads module paths that depend on the run's cwd and sys.path.
            unload_modules(set(sys.modules) - modules, declaring_packages())
        finally:
            os.chdir(cwd)
            os.environ.clear()
            os.environ.update(environ)
            sys.path[:] = path
            importlib.invalidate_caches()
