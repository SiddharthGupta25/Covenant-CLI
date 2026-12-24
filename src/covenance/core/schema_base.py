"""Base class for every Covenance file schema.

Unknown keys are errors (a typo must not pass silently), and rejected input
is never echoed in error text, so a literal secret cannot leak through one.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class CovenanceModel(BaseModel):
    """Strict, secret-safe base for all file models."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
