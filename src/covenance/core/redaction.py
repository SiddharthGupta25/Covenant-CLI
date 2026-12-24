"""Mask secrets and personal data before anything is stored or shown (VL-40, VL-62).

Redaction is best effort: it only finds what `privacy.redact` names, and the
values it saw under those names. The redactor never changes its input; it
returns a masked copy, so checks can still judge the raw trace. Pure: no I/O,
and core only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from covenance.core.trace import MessageStep, ToolCallStep, Trace, TraceError
from covenance.core.verdict import Verdict

MASK = "[REDACTED]"
# The password of `scheme://user:password@host`, greedy to the last `@`, so it may hold
# `/`, `?` or `#`. Digits followed by a path are a port: `https://h:80/a@b`.
_URL_PASSWORD = re.compile(r"(://[^/?#\s:@]*:)(?!\d*(?:[/?#\s]|$))\S*@")

_SECRET_NAME = (
    r"(?:api[-_]?key|secret[-_]?key|access[-_]?key|token|secret|password|passwd|pwd|authorization)"
)
# `--api-key=x`, `--api-key x`, `?token=x`, `"api_key": "x"` or `Authorization: Basic x`.
# A bare colon needs a space after it, so a `module:function` target is left alone.
# A secret reference is not a secret.
_NAMED_SECRET = re.compile(
    rf"""(?:{_SECRET_NAME}(?:\s*=|["']\s*:|:(?=\s)|\s)|[?&](?:key|sig|signature)=)"""
    r"""\s*["']?(?!env:|keyring:)[^\s"'=:&]""",
    re.IGNORECASE,
)
_SECRET_FLAG = re.compile(rf"--?[\w-]*{_SECRET_NAME}", re.IGNORECASE)
_BEARER = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{8,}", re.IGNORECASE)
# Well-known key formats, recognised wherever they appear.
_KEY_FORMAT = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{16,}|AIza[A-Za-z0-9_-]{30,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[A-Z0-9]{16})"
)
MIN_LITERAL_LENGTH = 4
"""Shorter field values are masked at their key only: masking them everywhere
would blank out ordinary text."""


def mask_secrets(value: Any) -> Any:
    """A copy of plain data with what looks like a secret masked in its strings.

    A URL password is masked in place. A string holding a value named like a
    secret (`--api-key=x`, `?token=x`), a bearer token or a well-known key
    format is masked whole, as is the list item after `--api-key`. It is best
    effort: an unnamed secret of another shape is not found.
    """
    if isinstance(value, str):
        text = _URL_PASSWORD.sub(lambda match: f"{match[1]}{MASK}@", value)
        # Where a secret ends cannot be told reliably, so hide the whole string.
        secrets = (_NAMED_SECRET, _BEARER, _KEY_FORMAT)
        return MASK if any(pattern.search(text) for pattern in secrets) else text
    if isinstance(value, Mapping):
        return {key: mask_secrets(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        masked: list[Any] = []
        after_flag = False
        for item in value:
            is_value = after_flag and isinstance(item, str)
            # A secret may start with one dash; two dashes are the next flag.
            is_value = is_value and not item.startswith(("--", "env:", "keyring:"))
            masked.append(MASK if is_value else mask_secrets(item))
            after_flag = isinstance(item, str) and _SECRET_FLAG.fullmatch(item) is not None
        return masked
    return value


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

    def for_trace(self, trace: Trace) -> Redactor:
        """A redactor that also masks, wherever they appear, the values `fields` hid in `trace`.

        An email masked in a tool argument is then masked in the reply too. Values
        are found in tool arguments and results, matched ignoring case, and
        skipped when shorter than `MIN_LITERAL_LENGTH` or boolean or null.
        """
        found: set[str] = set()
        for step in trace.steps:
            if isinstance(step, ToolCallStep):
                self._collect(step.model_dump(mode="json", include={"args", "result"}), found)
        redactor = Redactor(self._fields)
        redactor._patterns = self._patterns + tuple(
            re.compile(re.escape(literal), re.IGNORECASE) for literal in sorted(found)
        )
        return redactor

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

    def verdict(self, verdict: Verdict) -> Verdict:
        """A masked copy of `verdict`: its message and the inputs the check used."""
        return verdict.model_copy(
            update={"message": self.text(verdict.message), "inputs": self.value(verdict.inputs)}
        )

    def _collect(self, value: Any, found: set[str], hidden: bool = False) -> None:
        """Add to `found` the text of every scalar that sits under a redacted field."""
        if isinstance(value, Mapping):
            for key, item in value.items():
                if hidden:
                    self._collect(key, found, hidden)
                named = isinstance(key, str) and key.casefold() in self._fields
                self._collect(item, found, hidden or named)
        elif isinstance(value, list):
            for item in value:
                self._collect(item, found, hidden)
        elif (
            hidden
            and isinstance(value, str | int | float)
            and not isinstance(value, bool)
            and len(str(value)) >= MIN_LITERAL_LENGTH
        ):
            found.add(str(value))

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
