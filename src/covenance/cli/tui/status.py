"""What the status bar shows, read from stored files only.

Nothing here imports or calls the agent or project checks.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from covenance.core.exit_codes import VowError
from covenance.core.levels import LEVEL_NAMES
from covenance.services.explain_runs import list_run_ids
from covenance.services.trial_store import load_verdicts, run_dir

_PROJECT_FILE = "vow.yaml"


@dataclass(frozen=True)
class HomeStatus:
    """`project` is None outside a project; `level` is None when it is not known."""

    project: str | None
    level: int | None
    note: str
    """Why the level is unknown; empty when it is known."""

    @property
    def level_label(self) -> str:
        """Such as `L2 traced`, or the reason there is no level."""
        if self.level is None:
            return self.note
        return f"L{self.level} {LEVEL_NAMES[self.level]}"


def load_home_status(project_dir: Path) -> HomeStatus:
    """The project's folder name and the level reached by its latest stored run.

    A run holds one level per case run; the lowest is reported, so the screen
    never claims more than every case reached. Problems with stored files are
    reported in `note` instead of raised.
    """
    directory = project_dir.resolve()
    if not (directory / _PROJECT_FILE).is_file():
        return HomeStatus(project=None, level=None, note="run /init to start")
    name = directory.name
    try:
        run_ids = list_run_ids(directory)
        if not run_ids:
            return HomeStatus(project=name, level=None, note="no runs yet")
        files = sorted(run_dir(directory, run_ids[0]).glob("*.verdicts.yaml"))
        levels = [load_verdicts(path).connection_level for path in files]
    except (VowError, OSError):
        return HomeStatus(project=name, level=None, note="latest run unreadable")
    if not levels:
        return HomeStatus(project=name, level=None, note="latest run has no verdicts")
    return HomeStatus(project=name, level=min(levels), note="")
