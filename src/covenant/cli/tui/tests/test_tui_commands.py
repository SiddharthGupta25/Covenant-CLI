"""Parsing and Tab completion of the slash commands."""

from __future__ import annotations

import pytest

from covenant.cli.tui import art, commands
from covenant.cli.tui.commands import Command, Rejected, complete, parse


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/doctor", commands.DOCTOR),
        ("/doctor --connect", commands.DOCTOR_CONNECT),
        ("/lint", commands.LINT),
        ("/init", commands.INIT),
        ("/trial run", commands.TRIAL_RUN),
        ("/theme", commands.THEME),
        ("  /LINT  ", commands.LINT),
        ("/trial    run", commands.TRIAL_RUN),
    ],
)
def test_parse_known_command_returns_it(text: str, expected: Command) -> None:
    assert parse(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "\t"])
def test_parse_empty_input_asks_for_a_command(text: str) -> None:
    assert parse(text) == Rejected("Type a command, for example /doctor.")


@pytest.mark.parametrize(
    "text",
    ["/", "doctor", "/doc", "/trial", "/lint now", "/doctor --trace-out", "/doctor--connect"],
)
def test_parse_unknown_input_names_it(text: str) -> None:
    assert parse(text) == Rejected(f"Unknown command: {text}")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/d", "/doctor"),
        ("/l", "/lint"),
        ("/i", "/init"),
        ("/tr", "/trial run"),
        ("/trial ", "/trial run"),
        ("/th", "/theme"),
        ("/doctor ", "/doctor --connect"),
        ("/DOC", "/doctor"),
        ("  /li", "/lint"),
    ],
)
def test_complete_extends_to_what_every_match_shares(text: str, expected: str) -> None:
    assert complete(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "/", "/t", "/doctor", "/lint", "/x", "lint"])
def test_complete_leaves_input_it_cannot_extend(text: str) -> None:
    assert complete(text) == text


def test_home_screen_lists_every_command_in_order() -> None:
    rows = art.command_list().plain.split("\n")

    assert [row.split("  ")[0] for row in rows] == [
        "/doctor",
        "/doctor --connect",
        "/lint",
        "/init",
        "/trial run",
        "/theme",
    ]
