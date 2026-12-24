"""The status shown on the home screen."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.cli.tui.status import load_home_status
from covenance.core.verdicts_file import VerdictsFile
from covenance.services.trial_store import run_dir, save_verdicts


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "support-bot"
    project.mkdir()
    (project / "vow.yaml").write_text("version: 1\n", encoding="utf-8")
    return project


def _store(project: Path, run_id: str, case: str, level: int) -> None:
    save_verdicts(
        project, VerdictsFile(run_id=run_id, case=case, connection_level=level, verdicts=[])
    )


def test_status_outside_a_project_has_no_name_or_level(tmp_path: Path) -> None:
    status = load_home_status(tmp_path)

    assert (status.project, status.level) == (None, None)
    assert status.level_label == "run /init to start"


def test_status_without_runs_names_the_project_only(tmp_path: Path) -> None:
    status = load_home_status(_project(tmp_path))

    assert (status.project, status.level) == ("support-bot", None)
    assert status.level_label == "no runs yet"


def test_status_reports_the_lowest_level_of_the_latest_run(tmp_path: Path) -> None:
    project = _project(tmp_path)
    _store(project, "20261220T100000Z", "old", 1)
    _store(project, "20261221T100000Z-2", "older-attempt", 1)
    _store(project, "20261221T100000Z-10", "a", 3)
    _store(project, "20261221T100000Z-10", "b", 2)

    status = load_home_status(project)

    assert status.level_label == "L2 traced"


@pytest.mark.parametrize(
    ("content", "note"),
    [(None, "latest run has no verdicts"), ("version: [", "latest run unreadable")],
)
def test_status_of_a_latest_run_without_usable_verdicts_guesses_no_level(
    tmp_path: Path, content: str | None, note: str
) -> None:
    project = _project(tmp_path)
    _store(project, "20261220T100000Z", "old", 3)
    latest = run_dir(project, "20261221T100000Z")
    latest.mkdir(parents=True)
    if content is not None:
        (latest / "a.verdicts.yaml").write_text(content, encoding="utf-8")

    status = load_home_status(project)

    assert (status.level, status.note) == (None, note)
