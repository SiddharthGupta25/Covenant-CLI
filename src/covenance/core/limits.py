"""The hard stops of one case run: steps, seconds and cost (VL-54).

A step is a tool call or an agent reply, as the `max_steps` check counts them.
Cost is worked out from the tokens the agent reports, at the project's prices.
It is not a strict cap: tokens are known only after a model call has returned.
One `RunBudget` covers a whole case, so the turns of a conversation share it.
Waiting and timing are left to the caller; this module only keeps count.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from covenance.core.mocks import RunFailure

_TOKENS_PER_PRICE = Decimal(1000)


def token_cost(
    input_tokens: int, output_tokens: int, input_per_1k: float, output_per_1k: float
) -> Decimal:
    """The exact cost in USD, so that a total equal to a limit does not pass it."""
    return Decimal(input_tokens) / _TOKENS_PER_PRICE * Decimal(str(input_per_1k)) + Decimal(
        output_tokens
    ) / _TOKENS_PER_PRICE * Decimal(str(output_per_1k))


@dataclass(frozen=True)
class CostLimit:
    """`limits.max_cost_usd` with the prices needed to apply it."""

    max_usd: float
    input_per_1k: float
    output_per_1k: float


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


class CostLimitError(RunFailure):
    """The run's model calls cost more than `limits.max_cost_usd`."""

    def __init__(self, limit: float, cost: Decimal) -> None:
        super().__init__(
            f"The run passed limits.max_cost_usd ({limit:g} USD): "
            f"it cost {cost.normalize():f} USD. "
            "Raise it in `vow.yaml`, or make the agent use fewer tokens."
        )


class RunBudget:
    """What one case run may still spend."""

    def __init__(self, max_steps: int, max_seconds: float, cost: CostLimit | None = None) -> None:
        """`cost=None` (no prices set) leaves the cost of the run unlimited."""
        self.max_steps = max_steps
        self.max_seconds = max_seconds
        self.cost = cost
        self._input_tokens = 0
        self._output_tokens = 0
        self._steps = 0
        self._seconds = 0.0

    @property
    def remaining_seconds(self) -> float:
        """Time left, never negative."""
        return max(self.max_seconds - self._seconds, 0.0)

    def take_step(self) -> None:
        """Count one step. Raises `StepLimitError` when it would exceed the limit.

        A run already over its cost takes no more steps (`CostLimitError`).
        """
        self._check_cost()
        if self._steps >= self.max_steps:
            raise StepLimitError(self.max_steps)
        self._steps += 1

    def spend_tokens(self, input_tokens: int, output_tokens: int) -> None:
        """Add one model call. Raises `CostLimitError` once the total exceeds the limit."""
        self._input_tokens += input_tokens
        self._output_tokens += output_tokens
        self._check_cost()

    def _check_cost(self) -> None:
        if self.cost is None:
            return
        spent = token_cost(
            self._input_tokens,
            self._output_tokens,
            self.cost.input_per_1k,
            self.cost.output_per_1k,
        )
        if spent > Decimal(str(self.cost.max_usd)):
            raise CostLimitError(self.cost.max_usd, spent)

    def spend_seconds(self, seconds: float) -> None:
        """Add agent time. Raises `TimeLimitError` once the total exceeds the limit."""
        self._seconds += seconds
        if self._seconds > self.max_seconds:
            raise self.time_error()

    def time_error(self) -> TimeLimitError:
        """The failure for a run that is out of time."""
        return TimeLimitError(self.max_seconds)
