"""Check `@tool` declarations against `vow.yaml` (used by `trial run` and `doctor --connect`)."""

from __future__ import annotations

from collections.abc import Sequence

from covenance.adapters.python_adapter import ToolCheck
from covenance.adapters.recording import ToolInfo
from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.project_schema import ProjectConfig
from covenance.core.yaml_loader import LoadedYaml


def declaration_check(loaded: LoadedYaml, config: ProjectConfig) -> ToolCheck:
    """A check that raises `ConfigError` if a `@tool` and `vow.yaml` disagree on `changes_state`.

    A tool declared in only one place is fine; only a contradiction is an error.
    The adapter runs it before calling the agent, so a conflicting tool never
    executes. It sees the tools declared while the agent module was imported.
    """

    def check(declared: Sequence[ToolInfo]) -> None:
        errors: list[LocatedError] = []
        for info in declared:
            entry = config.tools.get(info.name)
            if entry is None or entry.changes_state == info.changes_state:
                continue
            errors.append(
                loaded.error(
                    ("tools", info.name, "changes_state"),
                    f"`@tool` marks {info.name!r} as changes_state={_flag(info.changes_state)} "
                    f"but vow.yaml says {_flag(entry.changes_state)}.",
                    "Make the decorator and vow.yaml agree.",
                )
            )
        if errors:
            raise ConfigError(errors)

    return check


def _flag(value: bool) -> str:
    return "true" if value else "false"
