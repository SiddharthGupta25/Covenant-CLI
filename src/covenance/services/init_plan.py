"""Pure planning for `vow init`: decide what to create or skip, without any I/O."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePath

from covenance.services.init_templates import STATE_DIR, TEMPLATES


class Action(StrEnum):
    """What init will do with an entry."""

    CREATE = "created"
    SKIP = "skipped"


class EntryKind(StrEnum):
    """Whether an entry is a file or a directory."""

    FILE = "file"
    DIR = "dir"


@dataclass(frozen=True)
class PlanEntry:
    """One planned path. `content` is set for files only."""

    path: PurePath
    kind: EntryKind
    action: Action
    content: str | None = None


@dataclass(frozen=True)
class InitPlan:
    """Ordered entries for one `vow init` run."""

    entries: tuple[PlanEntry, ...]


def plan_init(root: PurePath, existing: Collection[PurePath]) -> InitPlan:
    """Plan an init run under `root`.

    Anything already in `existing` is skipped, so a path the user edited is
    never overwritten and a second run plans no creations. Callers decide how
    `existing` is gathered; this function never touches the filesystem.
    """
    found = set(existing)

    def action_for(path: PurePath) -> Action:
        return Action.SKIP if path in found else Action.CREATE

    entries = [
        PlanEntry(root / name, EntryKind.FILE, action_for(root / name), content)
        for name, content in TEMPLATES.items()
    ]
    state = root / STATE_DIR
    entries.append(PlanEntry(state, EntryKind.DIR, action_for(state)))
    return InitPlan(tuple(entries))
