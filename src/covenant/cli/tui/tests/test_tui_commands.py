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
    ["/", "doctor", "/doc", "/trial", "/lint now", "/doctor --trace-outx", "/doctor--connect"],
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


@pytest.mark.parametrize(
    ("text", "file"),
    [
        ("/doctor --connect --trace-out trace.jsonl", "trace.jsonl"),
        ("/DOCTOR  --Connect --TRACE-OUT My Runs\\One.jsonl ", "My Runs\\One.jsonl"),
        ('/doctor --connect --trace-out "a  b.jsonl"', "a  b.jsonl"),
        ("/doctor --connect --trace-out 't.jsonl'", "t.jsonl"),
    ],
)
def test_parse_trace_out_keeps_the_file_as_typed(text: str, file: str) -> None:
    parsed = parse(text)

    assert isinstance(parsed, Command)
    assert (parsed.name, parsed.argument) == (commands.DOCTOR_CONNECT.name, file)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("/doctor --trace-out t.jsonl", "--trace-out needs --connect."),
        ("/doctor --trace-out", "--trace-out needs --connect."),
        ("/doctor --connect --trace-out", "--trace-out needs a file name."),
        ('/doctor --connect --trace-out ""', "--trace-out needs a file name."),
    ],
)
def test_parse_incomplete_trace_out_says_what_is_missing(text: str, message: str) -> None:
    assert parse(text) == Rejected(message)


def test_tab_completes_the_trace_option() -> None:
    assert complete("/doctor --connect ") == "/doctor --connect --trace-out"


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
