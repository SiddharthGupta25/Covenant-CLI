"""Tool declaration, as written under `tools:` in `vow.yaml` (VL-30, partial).

The tool's name is its key in `tools:`. The flag has no default on purpose: a
tool that is not declared as changing state must not be assumed read-only.
The Python `@tool` wrapper that will reuse this model comes in a later issue.
"""

from __future__ import annotations

from covenance.core.schema_base import CovenanceModel


class ToolDeclaration(CovenanceModel):
    """Whether calling a tool changes state in the outside world."""

    changes_state: bool
