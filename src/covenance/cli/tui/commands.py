"""The slash commands: what exists, how typed input is read and completed. No Textual."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace

from covenance.cli.output import printable


@dataclass(frozen=True)
class Command:
    """One command. `name` is the exact text typed, spaces included.

    `argument` is the text typed after an option that takes a value.
    """

    name: str
    description: str
    argument: str = ""


@dataclass(frozen=True)
class Rejected:
    """Input that is not a command, with the message to show for it."""

    message: str


DOCTOR = Command("/doctor", "check this machine")
DOCTOR_CONNECT = Command("/doctor --connect", "check and run the agent")
LINT = Command("/lint", "validate charters")
INIT = Command("/init", "new project")
TRIAL_RUN = Command("/trial run", "judge the agent")

# In home screen order.
COMMANDS: tuple[Command, ...] = (DOCTOR, DOCTOR_CONNECT, LINT, INIT, TRIAL_RUN)


# `--trace-out FILE` is the one option with a value: the rest of the line, spaces and all.
_TRACE_OUT = re.compile(
    r"/doctor\s+(?P<connect>--connect\s+)?--trace-out(?:\s+(?P<file>.*))?",
    re.IGNORECASE | re.DOTALL,
)
_TRACE_OUT_NAME = f"{DOCTOR_CONNECT.name} --trace-out"


def _parse_trace_out(match: re.Match[str]) -> Command | Rejected:
    if match["connect"] is None:
        return Rejected("--trace-out needs --connect.")
    file = (match["file"] or "").strip()
    if len(file) > 1 and file[0] == file[-1] and file[0] in "\"'":
        file = file[1:-1].strip()
    if not file:
        return Rejected("--trace-out needs a file name.")
    return replace(DOCTOR_CONNECT, argument=file)


def parse(text: str) -> Command | Rejected:
    """Match `text` against the commands, ignoring case and extra spaces.

    Only a whole command name matches, with no abbreviations. The one value accepted
    is the file of `/doctor --connect --trace-out FILE`, which keeps its case.
    """
    match = _TRACE_OUT.fullmatch(text.strip())
    if match:
        return _parse_trace_out(match)
    typed = " ".join(text.split())
    if not typed:
        return Rejected("Type a command, for example /doctor.")
    for command in COMMANDS:
        if command.name == typed.lower():
            return command
    return Rejected(f"Unknown command: {printable(typed)}")


def suggest(text: str) -> tuple[Command, ...]:
    """The commands that start with `text`, once it starts with `/`; otherwise none."""
    typed = re.sub(r"\s+", " ", text.lstrip().lower())
    if not typed.startswith("/"):
        return ()
    return tuple(command for command in COMMANDS if command.name.startswith(typed))


def complete(text: str) -> str:
    """Extend `text` as far as every matching command agrees; otherwise return it unchanged."""
    typed = text.lstrip().lower()
    names = [command.name for command in COMMANDS] + [_TRACE_OUT_NAME]
    matches = [name for name in names if name.startswith(typed)]
    if not typed or not matches:
        return text
    shared = os.path.commonprefix(matches)
    return shared if len(shared) > len(typed) else text
