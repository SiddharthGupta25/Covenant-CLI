"""The adapter contract (VL-25): every adapter turns one input into one `Trace`."""

from __future__ import annotations

from typing import Protocol

from covenance.core.trace import Trace


class AdapterError(Exception):
    """The agent could not be run at all (import failure, bad target or signature).

    Raised instead of returning a trace. An agent that runs and then fails is
    not an `AdapterError`: that failure is recorded in the trace. The adapter
    knows nothing about exit codes; the calling command maps this error.
    """


class Adapter(Protocol):
    """Runs the agent once for a message and records what happened."""

    async def run(self, message: str) -> Trace:
        """Return the trace of one run, or raise `AdapterError` if it cannot start."""
        ...
