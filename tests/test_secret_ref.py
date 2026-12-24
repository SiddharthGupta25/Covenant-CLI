"""Unit tests for the secret reference type (VL-09)."""

from __future__ import annotations

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from covenance.core.secrets import SecretRef


class _Holder(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    api_key: SecretRef


@pytest.mark.parametrize(
    "value",
    [
        "env:JUDGE_API_KEY",
        "env:_X",
        "env:A1_B2",
        "keyring:covenance/judge",
        "keyring:my-service/api_key.v2",
    ],
)
def test_secret_ref_valid_reference_is_kept_unexpanded(value: str) -> None:
    holder = _Holder(api_key=value)

    assert holder.api_key == value


@pytest.mark.parametrize(
    "value",
    [
        "sk-live-abc123",
        "",
        "env:",
        "env:lower_case",
        "env:1STARTS_WITH_DIGIT",
        "env:HAS SPACE",
        "ENV:UPPER_SCHEME",
        "keyring:",
        "keyring:no-slash",
        "keyring:/missing-service",
        "keyring:service/",
        "plain-password",
    ],
)
def test_secret_ref_literal_or_malformed_value_is_rejected(value: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        _Holder(api_key=value)

    assert "env:VAR" in str(excinfo.value)


def test_secret_ref_error_does_not_echo_the_literal_value() -> None:
    literal = "sk-live-SUPERSECRET"

    with pytest.raises(ValidationError) as excinfo:
        _Holder(api_key=literal)

    assert literal not in str(excinfo.value)
    assert literal not in repr(excinfo.value.errors(include_input=False))


def test_secret_ref_json_schema_declares_a_pattern() -> None:
    schema = _Holder.model_json_schema()

    assert "pattern" in schema["properties"]["api_key"]
