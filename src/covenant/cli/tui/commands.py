"""The slash commands: what exists, how typed input is read and completed. No Textual."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    """One command. `name` is the exact text typed, spaces included."""

    name: str
    description: str


@dataclass(frozen=True)
class Rejected:
    """Input that is not a command, with the message to show for it."""

    message: str


DOCTOR = Command("/doctor", "check this machine")
DOCTOR_CONNECT = Command("/doctor --connect", "check and run the agent")
LINT = Command("/lint", "validate charters")
INIT = Command("/init", "new project")
TRIAL_RUN = Command("/trial run", "judge the agent")
THEME = Command("/theme", "change colours")

# In home screen order.
COMMANDS: tuple[Command, ...] = (DOCTOR, DOCTOR_CONNECT, LINT, INIT, TRIAL_RUN, THEME)


def parse(text: str) -> Command | Rejected:
    """Match `text` against the commands, ignoring case and extra spaces.

    Only a whole command name matches: there are no arguments and no abbreviations.
    """
    typed = " ".join(text.split())
    if not typed:
        return Rejected("Type a command, for example /doctor.")
    for command in COMMANDS:
        if command.name == typed.lower():
            return command
    shown = "".join(character for character in typed if character.isprintable())
    return Rejected(f"Unknown command: {shown}")


def complete(text: str) -> str:
    """Extend `text` as far as every matching command agrees; otherwise return it unchanged."""
    typed = text.lstrip().lower()
    matches = [command.name for command in COMMANDS if command.name.startswith(typed)]
    if not typed or not matches:
        return text
    shared = os.path.commonprefix(matches)
    return shared if len(shared) > len(typed) else text
