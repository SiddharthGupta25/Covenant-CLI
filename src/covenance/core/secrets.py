"""Secret references (VL-09).

Secrets appear in project files only as a reference: `env:NAME` or
`keyring:SERVICE/KEY`. A literal value fails validation. The reference stays
a plain string here and is never expanded; resolving it is an adapter or
judge concern at call time.

Models that carry a `SecretRef` should set `hide_input_in_errors=True` so a
rejected literal is not echoed in Pydantic's error text.
"""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import AfterValidator, Field

_ENV = r"env:[A-Z_][A-Z0-9_]*"
_KEYRING = r"keyring:[A-Za-z0-9._-]+/[A-Za-z0-9._-]+"
SECRET_REF_PATTERN = rf"^(?:{_ENV}|{_KEYRING})$"
_SECRET_REF = re.compile(SECRET_REF_PATTERN)

_MESSAGE = "Use `env:VAR` or `keyring:service/key`. Never put the secret value in the file."


def _check_secret_ref(value: str) -> str:
    if not _SECRET_REF.fullmatch(value):
        raise ValueError(_MESSAGE)
    return value


SecretRef = Annotated[
    str,
    AfterValidator(_check_secret_ref),
    Field(json_schema_extra={"pattern": SECRET_REF_PATTERN}),
]
