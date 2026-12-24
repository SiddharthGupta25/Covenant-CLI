"""Comparing a stored run with a pin, and what changed in the project (VL-70)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from covenance.core.compare import Label, VersionChange
from covenance.core.exit_codes import UsageError
from covenance.core.located_error import ConfigError
from covenance.services.diff import DiffReport, diff_run
from covenance.services.pin import pin_run
from covenance.services.pin_store import pin_dir
from covenance.services.trial import run_trial
from covenance.services.trial_select import CaseSelector
from covenance.services.trial_store import load_manifest, run_dir, save_manifest

_NOW = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
_VOW = "version: 1\nagent: {adapter: python, target: app:run}\nversions: {agent: v1}\n"
_CHARTER = """\
version: 1
agent: helper
promises:
  - id: says-ok
    kind: must
    text: Replies ok.
    check: {type: contains, value: ok}
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _case(project: Path, case: str, said: str) -> None:
    _write(
        project / "cases" / f"{case}.yaml",
        f"version: 1\nid: {case}\ntests: [says-ok]\ninput: '{said}'\nmocks: {{}}\n",
    )


@pytest.fixture
def project(tmp_path: Path) -> Path:
    _write(tmp_path / "vow.yaml", _VOW)
    _write(tmp_path / "charter.yaml", _CHARTER)
    _write(tmp_path / "app.py", "def run(message):\n    return message\n")
    _case(tmp_path, "good", "ok")
    _case(tmp_path, "bad", "no")
    return tmp_path


def _trial(project: Path, *cases: str) -> str:
    return run_trial(project, CaseSelector(cases=cases), _NOW).run_id


def _pinned(project: Path) -> str:
    run_id = _trial(project)
    pin_run(project, "base", _NOW)
    return run_id


def _labels(report: DiffReport) -> dict[str, Label]:
    return {comparison.case: comparison.label for comparison in report.cases}


def test_diff_run_same_project_reports_no_change(project: Path) -> None:
    first = _pinned(project)
    second = _trial(project)

    report = diff_run(project, "base")

    assert (report.pin.run_id, report.run_id) == (first, second)
    assert _labels(report) == {"bad": Label.STILL_BROKEN, "good": Label.UNCHANGED}
    assert not report.changes.any


def test_diff_run_changed_project_reports_labels_and_changes(project: Path) -> None:
    _pinned(project)
    _write(project / "vow.yaml", _VOW.replace("agent: v1", "agent: v2, model: m2"))
    _write(project / "charter.yaml", _CHARTER.replace("Replies ok.", "Says ok."))
    _case(project, "good", "no")
    (project / "cases" / "bad.yaml").unlink()
    _case(project, "extra", "ok")
    _trial(project)

    report = diff_run(project, "base")

    assert _labels(report) == {"bad": Label.REMOVED, "extra": Label.NEW, "good": Label.BROKEN}
    assert report.changes.charter
    assert not report.changes.tools
    assert report.changes.cases == ("good",)
    assert report.changes.versions == (
        VersionChange("agent", "v1", "v2"),
        VersionChange("model", "unknown", "m2"),
    )


def test_diff_run_with_run_id_compares_that_run_and_marks_left_out_cases(project: Path) -> None:
    _pinned(project)
    selected = _trial(project, "good")
    _trial(project)

    report = diff_run(project, "base", run_id=selected)

    assert report.run_id == selected
    assert _labels(report) == {"bad": Label.NOT_COMPARED, "good": Label.UNCHANGED}


def test_diff_run_incomplete_latest_run_is_refused(project: Path) -> None:
    _pinned(project)
    path = run_dir(project, _trial(project)) / "run.yaml"
    stopped = load_manifest(path).model_copy(update={"status": "incomplete"})
    save_manifest(project, stopped)

    with pytest.raises(UsageError, match="incomplete and cannot be compared"):
        diff_run(project, "base")


def test_diff_run_without_fingerprints_is_refused(project: Path) -> None:
    _pinned(project)
    path = run_dir(project, _trial(project)) / "run.yaml"
    old = load_manifest(path).model_copy(update={"fingerprints": None, "versions": None})
    save_manifest(project, old)

    with pytest.raises(UsageError, match="before pins"):
        diff_run(project, "base")


@pytest.mark.parametrize(
    ("name", "run_id", "message"),
    [
        ("missing", None, "No pin named"),
        ("Bad Name", None, "Pin name"),
        ("base", "20200101T000000Z", "Unknown run id"),
    ],
)
def test_diff_run_unknown_pin_or_run_is_refused(
    project: Path, name: str, run_id: str | None, message: str
) -> None:
    _pinned(project)

    with pytest.raises(UsageError, match=message):
        diff_run(project, name, run_id=run_id)


@pytest.mark.parametrize("content", [None, "version: 1\n"])
def test_diff_run_damaged_pin_is_refused(project: Path, content: str | None) -> None:
    _pinned(project)
    path = pin_dir(project, "base") / "good.verdicts.yaml"
    if content is None:
        path.unlink()
    else:
        _write(path, content)

    with pytest.raises(ConfigError):
        diff_run(project, "base")


def test_diff_run_pin_holding_another_runs_verdicts_is_refused(project: Path) -> None:
    _pinned(project)
    other = run_dir(project, _trial(project)) / "good.verdicts.yaml"
    _write(pin_dir(project, "base") / "good.verdicts.yaml", other.read_text(encoding="utf-8"))

    with pytest.raises(UsageError, match="another run or case"):
        diff_run(project, "base")
