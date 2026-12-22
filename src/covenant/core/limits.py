"""The hard stops of one case run: `limits.max_steps` and `limits.max_seconds` (VL-54).

A step is a tool call or an agent reply, as the `max_steps` check counts them.
One `RunBudget` covers a whole case, so the turns of a conversation share it.
Waiting and timing are left to the caller; this module only keeps count.
"""

from __future__ import annotations

from covenant.core.mocks import RunFailure


class StepLimitError(RunFailure):
    """The run needed more steps than `limits.max_steps` allows."""

    def __init__(self, limit: int) -> None:
        super().__init__(
            f"The run passed limits.max_steps ({limit} steps). "
            "Raise it in `vow.yaml`, or stop the agent from looping."
        )


class TimeLimitError(RunFailure):
    """The run took longer than `limits.max_seconds` allows."""

    def __init__(self, limit: float) -> None:
        super().__init__(
            f"The run passed limits.max_seconds ({limit:g} s). "
            "Raise it in `vow.yaml`, or make the agent faster."
        )


class RunBudget:
    """What one case run may still spend."""

    def __init__(self, max_steps: int, max_seconds: float) -> None:
        self.max_steps = max_steps
        self.max_seconds = max_seconds
        self._steps = 0
        self._seconds = 0.0

    @property
    def remaining_seconds(self) -> float:
        """Time left, never negative."""
        return max(self.max_seconds - self._seconds, 0.0)

    def take_step(self) -> None:
        """Count one step. Raises `StepLimitError` when it would exceed the limit."""
        if self._steps >= self.max_steps:
            raise StepLimitError(self.max_steps)
        self._steps += 1

    def spend_seconds(self, seconds: float) -> None:
        """Add agent time. Raises `TimeLimitError` once the total exceeds the limit."""
        self._seconds += seconds
        if self._seconds > self.max_seconds:
            raise self.time_error()

    def time_error(self) -> TimeLimitError:
        """The failure for a run that is out of time."""
        return TimeLimitError(self.max_seconds)
