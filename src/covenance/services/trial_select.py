"""Find the cases of a project and pick the ones `vow trial run` should run (VL-20).

Selectors of one kind are alternatives (`--tag a --tag b` keeps cases with
either tag); different kinds must all match (`--tag a --case x` keeps only
`x`, and only if it has tag `a`). Reads files only.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PureWindowsPath

from covenance.core.case_schema import Case
from covenance.core.exit_codes import UsageError
from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import LoadedYaml, load_yaml_file
from covenance.services.lint import CASES_DIR, SUPPORTED_VERSIONS


@dataclass(frozen=True)
class ProjectCase:
    """A valid case with where it came from.

    `file` is the project-relative path with `/` separators on every OS, so
    `--file` globs and trace names behave the same on Windows and Linux.
    """

    file: str
    source: LoadedYaml
    model: Case


@dataclass(frozen=True)
class CaseSelector:
    """What the user asked for; an empty selector keeps every case."""

    cases: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    promises: tuple[str, ...] = ()
    files: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        """True when no option was given."""
        return not (self.cases or self.tags or self.promises or self.files)

    def describe(self) -> str:
        """The options as the user typed them, for the no-match message."""
        parts = [f"--{kind} {value}" for kind, values in self._kinds() for value in values]
        return " ".join(parts)

    def matches(self, case: ProjectCase) -> bool:
        """True if `case` satisfies every kind of selector that was given."""
        model = case.model
        return (
            _any_of(self.cases, lambda v: v == model.id)
            and _any_of(self.tags, lambda v: v in model.tags)
            and _any_of(self.promises, lambda v: v in model.tests)
            # Either separator, and a leading `./`, as shell completion types them.
            and _any_of(self.files, lambda v: fnmatchcase(case.file, PureWindowsPath(v).as_posix()))
        )

    def _kinds(self) -> list[tuple[str, tuple[str, ...]]]:
        return [
            ("case", self.cases),
            ("tag", self.tags),
            ("promise", self.promises),
            ("file", self.files),
        ]


def _any_of(values: Sequence[str], test: Callable[[str], bool]) -> bool:
    """An unused selector kind (no values) matches everything."""
    return not values or any(test(v) for v in values)


def load_cases(root: Path) -> list[ProjectCase]:
    """Load every `cases/*.yaml` in file order.

    Raises `ConfigError` (exit 3) listing the problems of every invalid case,
    so a broken case file is never silently skipped.
    """
    directory = root / CASES_DIR
    if not directory.is_dir():
        return []
    loaded: list[ProjectCase] = []
    problems: list[LocatedError] = []
    for path in sorted(p for p in directory.glob("*.yaml") if p.is_file()):
        name = f"{CASES_DIR}/{path.name}"
        try:
            source = load_yaml_file(path, name)
            loaded.append(
                ProjectCase(name, source, validate_model(source, Case, SUPPORTED_VERSIONS))
            )
        except ConfigError as exc:
            problems.extend(exc.errors)
    if problems:
        raise ConfigError(problems)
    return loaded


def select_cases(cases: Sequence[ProjectCase], selector: CaseSelector) -> list[ProjectCase]:
    """The cases matching `selector`, in file order.

    Raises `UsageError` (exit 3) when none match, naming the options, so a
    typo never turns into a run that tests nothing.
    """
    chosen = [case for case in cases if selector.matches(case)]
    if chosen:
        return chosen
    if selector.is_empty:
        raise UsageError(f"No cases found in {CASES_DIR}/. Add a case or run `vow draft lint`.")
    plural = "" if len(cases) == 1 else "s"
    raise UsageError(
        f"No case matches {selector.describe()} ({len(cases)} case{plural} in project)."
    )
