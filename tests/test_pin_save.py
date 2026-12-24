"""Which run can be pinned, and what the pin records (VL-51, VL-60, VL-61)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from covenance.core.exit_codes import UsageError
from covenance.core.located_error import ConfigError
from covenance.core.run_manifest import RunManifest
from covenance.services.pin import pin_run
from covenance.services.pin_store import load_pin, pins_dir
from covenance.services.trial import run_trial
from covenance.services.trial_select import CaseSelector
from covenance.services.trial_store import load_manifest, run_dir, save_manifest

_NOW = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
_LATER = datetime(2026, 12, 22, 11, 0, tzinfo=UTC)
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


@pytest.fixture
def project(tmp_path: Path) -> Path:
    _write(
        tmp_path / "vow.yaml",
        "version: 1\nagent: {adapter: python, target: app:run}\nversions: {agent: v1}\n",
    )
    _write(tmp_path / "charter.yaml", _CHARTER)
    _write(tmp_path / "app.py", "def run(message):\n    return message\n")
    for case, said in (("good", "ok"), ("bad", "no")):
        _write(
            tmp_path / "cases" / f"{case}.yaml",
            f"version: 1\nid: {case}\ntests: [says-ok]\ninput: '{said}'\nmocks: {{}}\n",
        )
    return tmp_path


def _trial(project: Path, *cases: str) -> str:
    return run_trial(project, CaseSelector(cases=cases), _NOW).run_id


def _manifest(project: Path, run_id: str) -> RunManifest:
    return load_manifest(run_dir(project, run_id) / "run.yaml")


def test_pin_run_records_the_run_versions_and_results(project: Path) -> None:
    run_id = _trial(project)

    pin = pin_run(project, "first", _LATER, note="by hand")

    manifest = _manifest(project, run_id)
    assert load_pin(project, "first") == pin
    assert (pin.run_id, pin.created, pin.note) == (run_id, _LATER, "by hand")
    assert (pin.versions, pin.fingerprints) == (manifest.versions, manifest.fingerprints)
    assert pin.case_runs == ["bad", "good"]
    assert pin.results.model_dump() == {"cases": 2, "kept": 1, "broken": 1, "undecided": 0}
    assert pin.connection_level == 1


def test_pin_run_defaults_to_the_latest_run_and_accepts_a_run_id(project: Path) -> None:
    first = _trial(project, "good")
    second = _trial(project, "bad")

    assert pin_run(project, "latest", _LATER).run_id == second
    assert pin_run(project, "chosen", _LATER, run_id=first).case_runs == ["good"]


def test_pin_run_incomplete_latest_run_is_refused_not_skipped(project: Path) -> None:
    _trial(project)
    run_id = _trial(project)
    stopped = _manifest(project, run_id).model_copy(update={"status": "incomplete"})
    save_manifest(project, stopped)

    with pytest.raises(UsageError, match="incomplete"):
        pin_run(project, "first", _LATER)

    assert not pins_dir(project).exists()


def test_pin_run_without_fingerprints_is_refused(project: Path) -> None:
    run_id = _trial(project)
    old = _manifest(project, run_id).model_copy(update={"fingerprints": None, "versions": None})
    save_manifest(project, old)

    with pytest.raises(UsageError, match="before pins"):
        pin_run(project, "first", _LATER)


def test_pin_run_without_any_stored_case_is_refused(project: Path) -> None:
    run_id = _trial(project)
    for path in run_dir(project, run_id).glob("*.verdicts.yaml"):
        path.unlink()

    with pytest.raises(UsageError, match="0 of 2"):
        pin_run(project, "first", _LATER)


@pytest.mark.parametrize(
    ("name", "content"), [("good.yaml", None), ("good.verdicts.yaml", "version: 1\n")]
)
def test_pin_run_damaged_run_file_is_refused(project: Path, name: str, content: str | None) -> None:
    path = run_dir(project, _trial(project)) / name
    if content is None:
        path.unlink()
    else:
        _write(path, content)

    with pytest.raises(ConfigError):
        pin_run(project, "first", _LATER)


@pytest.mark.parametrize(
    ("name", "run_id", "message"),
    [("Bad Name", None, "Pin name"), ("first", "20200101T000000Z", "Unknown run id")],
)
def test_pin_run_bad_name_or_run_id_is_refused(
    project: Path, name: str, run_id: str | None, message: str
) -> None:
    _trial(project)

    with pytest.raises(UsageError, match=message):
        pin_run(project, name, _LATER, run_id=run_id)


def test_pin_run_taken_name_is_refused(project: Path) -> None:
    _trial(project)
    pin_run(project, "first", _LATER)

    with pytest.raises(UsageError, match="already exists"):
        pin_run(project, "first", _LATER)


def test_pin_run_without_any_run_is_refused(project: Path) -> None:
    with pytest.raises(UsageError, match="No stored runs"):
        pin_run(project, "first", _LATER)
