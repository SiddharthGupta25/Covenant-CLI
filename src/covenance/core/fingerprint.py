"""Stable fingerprints of parsed project files (VL-60).

A fingerprint covers content, not bytes: it is taken from what YAML or JSON
parsed to, so comments, key order, layout and line endings do not change it and
Windows and Linux agree. Writing out a default value explicitly does change it.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date

from covenance.core.schema_base import CovenanceModel


class Fingerprints(CovenanceModel):
    """What a run judged: the charter, every case of the project and the declared tools."""

    charter: str
    cases: dict[str, str]
    """Case id -> fingerprint of the case and its dataset rows."""
    tools: str


def _canonical(value: object) -> object:
    """`value` with text keys and dates, as JSON needs them (YAML allows neither)."""
    if isinstance(value, dict):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_canonical(item) for item in value]
    if isinstance(value, date):  # includes datetime
        return value.isoformat()
    return value


def fingerprint(value: object) -> str:
    """`sha256:<hex>` of `value` (plain data from YAML or JSON)."""
    text = json.dumps(_canonical(value), sort_keys=True, separators=(",", ":"))
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"
