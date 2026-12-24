"""Filesystem side of `vow init`: discover existing paths and apply a plan."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

from covenance.core.exit_codes import EnvironmentFailure
from covenance.services.init_plan import Action, EntryKind, InitPlan, PlanEntry, plan_init
from covenance.services.init_templates import STATE_DIR, TEMPLATES


def existing_paths(root: Path) -> set[Path]:
    """Return which init-managed paths already exist under `root` (symlinks count)."""
    names = [*TEMPLATES, STATE_DIR]
    return {root / n for n in names if os.path.lexists(root / n)}


def apply_plan(plan: InitPlan) -> tuple[PlanEntry, ...]:
    """Carry out `plan` and return entries with the action actually taken.

    Files are opened in exclusive-create mode, so a file that appears after
    planning is reported as skipped rather than overwritten.

    Raises:
        EnvironmentFailure: a path cannot be created (e.g. read-only target).
    """
    return tuple(_apply_entry(entry) for entry in plan.entries)


def plan_project(root: Path) -> InitPlan:
    """What `vow init` would do in `root`. Writes nothing.

    Raises:
        EnvironmentFailure: `root`, or a folder init has to write into, exists
            but is not a directory. Checked before anything is written, because
            creating a file below it would look like the file already existing.
    """
    if root.exists() and not root.is_dir():
        raise EnvironmentFailure(f"cannot write {root}: not a directory")
    plan = plan_init(root, existing_paths(root))
    for entry in plan.entries:
        if entry.action is Action.CREATE:
            _require_folders(Path(entry.path), root)
    return plan


def _require_folders(path: Path, root: Path) -> None:
    """Fail if something between `root` and `path` is there but is not a directory."""
    for parent in path.parents:
        if parent == root:
            return
        if os.path.lexists(parent) and not parent.is_dir():
            raise EnvironmentFailure(f"cannot write {path}: {parent} is not a directory")


def init_project(root: Path) -> tuple[PlanEntry, ...]:
    """Plan and apply `vow init` for `root`, creating `root` if needed.

    Raises:
        EnvironmentFailure: as `plan_project` and `apply_plan`.
    """
    return apply_plan(plan_project(root))


def _apply_entry(entry: PlanEntry) -> PlanEntry:
    if entry.action is Action.SKIP:
        return entry
    path = Path(entry.path)
    try:
        if entry.kind is EntryKind.DIR:
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(entry.content or "")
    except FileExistsError:
        return replace(entry, action=Action.SKIP)
    except OSError as exc:
        raise EnvironmentFailure(f"cannot write {path}: {exc.strerror or exc}") from exc
    return entry
