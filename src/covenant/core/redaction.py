"""Mask secrets and personal data before anything is stored or shown (VL-40, VL-62).

Redaction is best effort: it only finds what `privacy.redact` names. The
redactor never changes its input; it returns a masked copy, so checks can still
judge the raw trace. Pure: no I/O, and core only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from covenant.core.trace import MessageStep, ToolCallStep, Trace, TraceError

MASK = "[REDACTED]"


class Redactor:
    """Masks values by key name (`fields`) and text by regular expression (`patterns`).

    `fields` match a mapping key exactly, ignoring case, at any depth, and mask
    the whole value under it. `patterns` mask the matched part of every string
    (keys included); a number whose text matches is masked whole. Patterns must
    already be valid regular expressions.
    """

    def __init__(self, fields: Iterable[str] = (), patterns: Iterable[str] = ()) -> None:
        self._fields = frozenset(name.casefold() for name in fields)
        self._patterns = tuple(re.compile(pattern) for pattern in patterns)

    def text(self, text: str) -> str:
        """`text` with every pattern match masked.

        All patterns are matched against the original text and overlapping
        matches are merged, so one mask cannot stop another pattern matching.
        """
        spans = sorted(
            match.span()
            for pattern in self._patterns
            for match in pattern.finditer(text)
            if match.group()
        )
        merged: list[tuple[int, int]] = []
        for start, end in spans:
            if merged and start < merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        pieces: list[str] = []
        position = 0
        for start, end in merged:
            pieces += [text[position:start], MASK]
            position = end
        pieces.append(text[position:])
        return "".join(pieces)

    def value(self, value: Any) -> Any:
        """A masked copy of plain data (mappings, lists, tuples and scalars)."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, Mapping):
            return self._mapping(value)
        if isinstance(value, list | tuple):
            return [self.value(item) for item in value]
        if isinstance(value, int | float) and not isinstance(value, bool):
            return MASK if self.text(str(value)) != str(value) else value
        return value

    def trace(self, trace: Trace) -> Trace:
        """A masked copy of `trace`: messages, tool arguments, results and errors.

        Tool arguments and results come back as JSON-compatible data.
        """
        return trace.model_copy(
            update={
                "steps": [self._step(step) for step in trace.steps],
                "errors": [self._error(error) for error in trace.errors],
            }
        )

    def _mapping(self, mapping: Mapping[Any, Any]) -> dict[Any, Any]:
        masked: dict[Any, Any] = {}
        for key, item in mapping.items():
            hidden = isinstance(key, str) and key.casefold() in self._fields
            new_key = self.text(key) if isinstance(key, str) else key
            # Two keys may mask to the same text; number them so no entry is lost.
            unique, number = new_key, 1
            while unique in masked:
                number += 1
                unique = f"{new_key} ({number})"
            masked[unique] = MASK if hidden else self.value(item)
        return masked

    def _step(self, step: MessageStep | ToolCallStep) -> MessageStep | ToolCallStep:
        if isinstance(step, MessageStep):
            return step.model_copy(update={"content": self.text(step.content)})
        data = step.model_dump(mode="json", include={"args", "result"})
        return step.model_copy(
            update={
                "args": self._mapping(data["args"]),
                "result": self.value(data["result"]),
                "error": None if step.error is None else self._error(step.error),
            }
        )

    def _error(self, error: TraceError) -> TraceError:
        return error.model_copy(update={"message": self.text(error.message)})
