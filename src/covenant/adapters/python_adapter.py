"""Python adapter: call `module:function` as `run(message, session) -> str` (VL-23, VL-47).

Each run starts clean: the target module (and anything it imports for the first
time) is loaded fresh and dropped afterwards, `session` is a new dict, and the
working directory, environment variables and `sys.path` are restored on exit.
Those are process-wide, so runs through one adapter must not overlap; cases run
one after another until concurrency arrives.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import os
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from covenant.adapters.base import AdapterError
from covenant.core.trace import MessageStep, Trace, TraceError, Usage

Clock = Callable[[], float]


@contextmanager
def _isolated_process_state(project_dir: Path) -> Iterator[None]:
    """Run inside `project_dir`, then put cwd, environment, path and modules back."""
    cwd = Path.cwd()
    environ = dict(os.environ)
    path = list(sys.path)
    modules = set(sys.modules)
    sys.path.insert(0, str(project_dir))
    os.chdir(project_dir)
    try:
        yield
    finally:
        os.chdir(cwd)
        os.environ.clear()
        os.environ.update(environ)
        sys.path[:] = path
        for name in set(sys.modules) - modules:
            del sys.modules[name]
        importlib.invalidate_caches()


def _split_target(target: str) -> tuple[str, str]:
    module, sep, function = target.partition(":")
    if not sep or not module or not function:
        raise AdapterError(f"Agent target {target!r} must look like `module:function`.")
    return module, function


def _takes_session(function: Callable[..., Any]) -> bool:
    """True if `function` accepts `(message, session)`; False if only `(message)`.

    Raises TypeError when it accepts neither. A signature that cannot be
    inspected (some builtins) is assumed to take both.
    """
    try:
        signature = inspect.signature(function)
    except ValueError:
        return True
    try:
        signature.bind("message", {})
    except TypeError:
        signature.bind("message")
        return False
    return True


def _check_signature(target: str, function: Callable[..., Any]) -> None:
    try:
        _takes_session(function)
    except TypeError as exc:
        raise AdapterError(
            f"{target!r} must accept (message) or (message, session), "
            f"like `run(message, session) -> str`: {exc}"
        ) from exc


def _load(target: str) -> Callable[..., Any]:
    """Import the target function and check its signature."""
    module_name, function_name = _split_target(target)
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise AdapterError(f"Cannot import module {module_name!r}: {exc}") from exc
    except Exception as exc:  # user code ran at import time and failed
        raise AdapterError(f"Importing {module_name!r} raised {type(exc).__name__}: {exc}") from exc
    function = getattr(module, function_name, None)
    if function is None:
        raise AdapterError(f"Module {module_name!r} has no function {function_name!r}.")
    if not callable(function):
        raise AdapterError(f"{target!r} is not callable.")
    _check_signature(target, function)
    return function  # type: ignore[no-any-return]


class PythonAdapter:
    """Runs a Python agent function and records one run as a `Trace`."""

    def __init__(self, target: str, project_dir: Path, clock: Clock = time.perf_counter) -> None:
        self._target = target
        self._project_dir = project_dir
        self._clock = clock

    async def run(self, message: str) -> Trace:
        """Call the agent once. Exceptions it raises are recorded, not propagated."""
        with _isolated_process_state(self._project_dir):
            function = _load(self._target)
            args: tuple[Any, ...] = (message, {}) if _takes_session(function) else (message,)
            started = self._clock()
            error: TraceError | None = None
            reply: str | None = None
            try:
                if inspect.iscoroutinefunction(function):
                    result = await function(*args)
                else:  # keep a blocking agent off the caller's event loop
                    result = await asyncio.to_thread(function, *args)
                    if inspect.isawaitable(result):
                        result = await result
            except Exception as exc:
                error = TraceError(kind=type(exc).__name__, message=str(exc))
            else:
                if isinstance(result, str):
                    reply = result
                else:
                    error = TraceError(
                        kind="InvalidReturn",
                        message=f"Agent returned {type(result).__name__}, expected str.",
                    )
            seconds = max(self._clock() - started, 0.0)

        steps: list[MessageStep] = [MessageStep(step=1, role="user", content=message)]
        if reply is not None:
            steps.append(MessageStep(step=2, role="assistant", content=reply, seconds=seconds))
        return Trace(
            steps=list(steps),
            errors=[error] if error is not None else [],
            usage=Usage(seconds=seconds),
        )
