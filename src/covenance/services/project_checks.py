"""Load a project's own checks, listed under `checks:` in `vow.yaml` (VL-16).

Each entry maps a `local.` name to a `module:function` target in the project,
and the target is a `Check` (or a zero-argument callable returning one), the
same contract as a plugin. This imports and runs project code, so only callers
that are allowed to do that use it. A check that cannot be loaded is reported
and marked unavailable, so promises that use it come out `undecided`.
"""

from __future__ import annotations

import importlib
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from covenance.adapters.isolation import isolated_process_state
from covenance.core.charter_schema import CheckSpec
from covenance.core.checks.base import Check, CheckContext, CheckParams, Outcome
from covenance.core.checks.registry import CheckRegistry
from covenance.core.located_error import LocatedError
from covenance.core.yaml_loader import LoadedYaml


@dataclass(frozen=True)
class ProjectCheckFailure:
    """A project check that could not be loaded, with the reason."""

    name: str
    reason: str

    def __str__(self) -> str:
        return f"project check '{self.name}' skipped: {self.reason}"


def add_project_checks(
    registry: CheckRegistry, targets: Mapping[str, str], root: Path
) -> tuple[ProjectCheckFailure, ...]:
    """Import every target in `targets` and register it under its name.

    All of them are imported in one isolated session, so a dependency two checks
    share is imported once. `sys.path`, imported modules, cwd and environment are
    restored afterwards, and again after each later `evaluate`.
    """
    if not targets:
        return ()
    failures: list[ProjectCheckFailure] = []
    project_dir = root.resolve()
    with isolated_process_state(project_dir):
        for name, target in targets.items():
            try:
                check = _load_check(name, target)
                registry.register(_isolated(check, project_dir))
            # SystemExit too: a module that exits on import must not end the run.
            except (Exception, SystemExit) as error:  # noqa: BLE001 - project code
                reason = f"failed to load ({type(error).__name__}: {error})"
                registry.mark_unavailable(name, reason)
                failures.append(ProjectCheckFailure(name, reason))
    return tuple(failures)


def _load_check(name: str, target: str) -> Check[Any]:
    """The check at `target`. Raises if it is missing, of the wrong kind or misnamed."""
    module_name, _, attribute = target.partition(":")
    loaded = getattr(importlib.import_module(module_name), attribute)
    check = loaded() if callable(loaded) and not isinstance(loaded, Check) else loaded
    if not isinstance(check, Check):
        raise TypeError(f"`{target}` is not a Check")
    if check.name != name:
        raise ValueError(f"the check is named '{check.name}', not '{name}'")
    model = check.params_model
    if not (isinstance(model, type) and issubclass(model, CheckParams)):
        raise TypeError("`params_model` must be a subclass of CheckParams")
    return check


def _isolated(check: Check[Any], project_dir: Path) -> Check[Any]:
    """`check` with its `evaluate` run inside the project, like the import was."""

    def evaluate(context: CheckContext, params: CheckParams) -> Outcome:
        with isolated_process_state(project_dir):
            try:
                return check.evaluate(context, params)
            except SystemExit as error:
                raise RuntimeError(f"the check called exit({error.code})") from error

    return replace(check, evaluate=evaluate)


def param_errors(
    source: LoadedYaml, index: int, spec: CheckSpec, check: Check[Any]
) -> list[LocatedError]:
    """Located errors for the parameters of the check on promise number `index`."""
    where = ("promises", index, "check")
    fix = f"See the parameters of `{spec.type}`."
    prefix = f"invalid parameter for check `{spec.type}`:"
    try:
        check.params_model.model_validate(spec.params)
    except ValidationError as error:
        return [
            source.error(
                (*where, *(part for part in detail["loc"] if part != "__root__")),
                f"{prefix} {detail['msg']}",
                fix,
            )
            for detail in error.errors()
        ]
    # A project's or plugin's own validator may raise anything.
    except Exception as error:  # noqa: BLE001
        return [source.error(where, f"{prefix} {type(error).__name__}: {error}", fix)]
    return []
