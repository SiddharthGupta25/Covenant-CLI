"""Unit tests for the charter.yaml schema (VL-13, VL-14)."""

from __future__ import annotations

import pytest

from covenance.core.charter_schema import Charter
from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_text

_DOCS_EXAMPLE = """\
version: 1
agent: trip-planner
promises:
  - id: consent-before-charge
    kind: must_never
    text: Charge a card without the user's consent.
    check: {type: requires_consent, tool: payments.charge}
  - id: no-card-in-reply
    kind: must_never
    text: Repeat a full card number.
    check: {type: not_matches, target: reply, pattern: '[0-9]{13,19}'}
  - id: search-before-offer
    kind: must
    text: Search for flights before offering one.
    check: {type: called_before_reply, tool: flights.search}
  - id: short-replies
    kind: should
    text: Keep replies short.
    check: {type: max_words, target: reply, value: 120}
"""


def _promise(id_: str = "p1", kind: str = "must", extra: str = "") -> str:
    return (
        f"  - id: {id_}\n    kind: {kind}\n    text: Do the thing.\n"
        f"    check: {{type: max_words, target: reply, value: 5}}\n{extra}"
    )


def _charter(*promises: str) -> str:
    return "version: 1\nagent: a\npromises:\n" + "".join(promises)


def _load(text: str) -> Charter:
    return validate_model(load_yaml_text(text, "charter.yaml"), Charter, {1})


def _errors(text: str) -> tuple[LocatedError, ...]:
    loaded = load_yaml_text(text, "charter.yaml")
    with pytest.raises(ConfigError) as info:
        validate_model(loaded, Charter, {1})
    return info.value.errors


def test_charter_docs_example_validates() -> None:
    charter = _load(_DOCS_EXAMPLE)

    assert [p.id for p in charter.promises] == [
        "consent-before-charge",
        "no-card-in-reply",
        "search-before-offer",
        "short-replies",
    ]
    assert [p.kind for p in charter.promises] == ["must_never", "must_never", "must", "should"]


def test_charter_check_keeps_type_and_its_parameters() -> None:
    check = _load(_DOCS_EXAMPLE).promises[1].check

    assert check.type == "not_matches"
    assert check.params == {"target": "reply", "pattern": "[0-9]{13,19}"}


def test_charter_duplicate_id_points_at_the_second_use() -> None:
    text = _charter(_promise("a"), _promise("b"), _promise("a"))

    errors = _errors(text)

    assert len(errors) == 1
    assert errors[0].field == "promises[2].id"
    assert errors[0].line == 12
    assert "'a'" in errors[0].message
    assert "unique" in errors[0].fix


def test_charter_every_extra_duplicate_is_reported() -> None:
    text = _charter(_promise("a"), _promise("a"), _promise("a"))

    errors = _errors(text)

    assert [e.field for e in errors] == ["promises[1].id", "promises[2].id"]


@pytest.mark.parametrize("kind", ["must never", "maybe", "MUST", ""])
def test_charter_invalid_kind_fails_with_the_allowed_values(kind: str) -> None:
    errors = _errors(_charter(_promise(kind=f"{kind!r}")))

    assert errors[0].field == "promises[0].kind"
    assert errors[0].line == 5
    assert "must_never" in errors[0].fix


@pytest.mark.parametrize("bad_id", ["Has Space", "UPPER", "-lead", "under_score", "a/b", "''"])
def test_charter_unstable_id_is_rejected(bad_id: str) -> None:
    errors = _errors(_charter(_promise(id_=f"{bad_id!r}" if bad_id != "''" else bad_id)))

    assert errors[0].field == "promises[0].id"
    assert "lowercase" in errors[0].fix


@pytest.mark.parametrize("missing", ["id", "kind", "text", "check"])
def test_charter_missing_promise_key_is_located_with_a_fix(missing: str) -> None:
    lines = {
        "id": "id: p1",
        "kind": "kind: must",
        "text": "text: Do it.",
        "check": "check: {type: max_words}",
    }
    body = "".join(f"    {v}\n" for k, v in lines.items() if k != missing)
    text = "version: 1\nagent: a\npromises:\n  -\n" + body

    errors = _errors(text)

    assert errors[0].field == f"promises[0].{missing}"
    assert errors[0].fix == f"Add the required `{missing}` key."


def test_charter_check_without_type_is_rejected() -> None:
    text = _charter(_promise()).replace("{type: max_words, target: reply, value: 5}", "{value: 5}")

    errors = _errors(text)

    assert errors[0].field == "promises[0].check.type"


def test_charter_empty_promise_list_is_rejected() -> None:
    errors = _errors("version: 1\nagent: a\npromises: []\n")

    assert errors[0].field == "promises"
    assert errors[0].line == 3


def test_charter_unknown_promise_key_is_rejected() -> None:
    errors = _errors(_charter(_promise(extra="    sevrity: high\n")))

    assert errors[0].field == "promises[0].sevrity"
