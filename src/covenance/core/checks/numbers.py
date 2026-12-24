"""Read a number out of arbitrary trace data, exactly."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation


def to_decimal(value: object) -> Decimal | None:
    """`value` as an exact finite `Decimal`, or None if it is not a number.

    Accepts int, float and numeric text. A bool is not a number here (`True` must
    not pass as 1); NaN and infinities are not numbers either. A float goes
    through its shortest text form, so 0.1 means exactly 0.1.
    """
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, int):
            number = Decimal(value)
        elif isinstance(value, float):
            number = Decimal(str(value))
        elif isinstance(value, str):
            number = Decimal(value.strip())
        else:
            return None
    except InvalidOperation:
        return None
    return number if number.is_finite() else None
