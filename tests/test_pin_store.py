"""Pin model and storage (VL-60, VL-61)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from covenance.core.exit_codes import UsageError
from covenance.core.fingerprint import Fingerprints
from covenance.core.located_error import ConfigError
from covenance.core.pin import Pin, PinResults
from covenance.core.project_schema import Versions
from covenance.services.pin_store import load_pin, pin_dir, pins_dir, save_pin


def _pin(name: str = "first-good", note: str = "checked by hand") -> Pin:
    return Pin(
        name=name,
        created=datetime(2026, 12, 22, 10, 20, tzinfo=UTC),
        note=note,
        run_id="20261222T100000Z",
        versions=Versions(agent="v1"),
        fingerprints=Fingerprints(charter="sha256:a", cases={"one": "sha256:b"}, tools="sha256:c"),
        connection_level=3,
        results=PinResults(cases=2, kept=2, broken=0, undecided=0),
        case_runs=["one--1", "one--2"],
    )


def _run_folder(root: Path, case_runs: tuple[str, ...] = ("one--1", "one--2")) -> Path:
    folder = root / "run"
    folder.mkdir()
    for case_run in case_runs:
        for name in (f"{case_run}.yaml", f"{case_run}.verdicts.yaml"):
            (folder / name).write_text(f"file: {name}\n", encoding="utf-8", newline="\n")
    return folder


def test_save_pin_stores_the_pin_and_copies_its_files(tmp_path: Path) -> None:
    run = _run_folder(tmp_path)

    folder = save_pin(tmp_path, _pin(), run)

    assert folder == tmp_path / ".covenance" / "pins" / "first-good"
    assert load_pin(tmp_path, "first-good") == _pin()
    assert sorted(p.name for p in folder.iterdir()) == sorted(
        ["pin.yaml", *(p.name for p in run.iterdir())]
    )
    for source in run.iterdir():
        assert (folder / source.name).read_bytes() == source.read_bytes()
    text = (folder / "pin.yaml").read_bytes()
    assert text.startswith(b"version: 1\n")
    assert b"\r" not in text


def test_save_pin_existing_name_is_refused_and_unchanged(tmp_path: Path) -> None:
    run = _run_folder(tmp_path)
    save_pin(tmp_path, _pin(), run)
    before = (pin_dir(tmp_path, "first-good") / "pin.yaml").read_bytes()

    with pytest.raises(UsageError, match="already exists"):
        save_pin(tmp_path, _pin(note="other"), run)

    assert (pin_dir(tmp_path, "first-good") / "pin.yaml").read_bytes() == before
    assert [p.name for p in pins_dir(tmp_path).iterdir()] == ["first-good"]


def test_save_pin_missing_run_file_leaves_no_pin(tmp_path: Path) -> None:
    run = _run_folder(tmp_path, ("one--1",))

    with pytest.raises(ConfigError, match=r"one--2\.yaml"):
        save_pin(tmp_path, _pin(), run)

    assert list(pins_dir(tmp_path).iterdir()) == []


@pytest.mark.parametrize("name", ["", "Good", "a b", "../up", "-x", "con", "nul", "com1", "lpt9"])
def test_pin_bad_name_is_rejected(name: str) -> None:
    with pytest.raises(ValidationError):
        _pin(name)


@pytest.mark.parametrize("name", ["../up", "con", "Nope"])
def test_load_pin_bad_name_is_a_usage_error(tmp_path: Path, name: str) -> None:
    with pytest.raises(UsageError, match="Pin name"):
        load_pin(tmp_path, name)


def test_load_pin_unknown_name_is_a_usage_error(tmp_path: Path) -> None:
    with pytest.raises(UsageError, match="No pin named 'absent'"):
        load_pin(tmp_path, "absent")


def test_load_pin_renamed_folder_is_rejected(tmp_path: Path) -> None:
    save_pin(tmp_path, _pin(), _run_folder(tmp_path))
    pin_dir(tmp_path, "first-good").rename(pin_dir(tmp_path, "renamed"))

    with pytest.raises(UsageError, match="first-good"):
        load_pin(tmp_path, "renamed")


@pytest.mark.parametrize(
    "change",
    [
        {"case_runs": ["../escape", "one--2"]},
        {"case_runs": ["one--1"]},
        {"created": "2026-12-22T10:20:00"},
        {"connection_level": 4},
    ],
)
def test_pin_inconsistent_content_is_rejected(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Pin.model_validate({**_pin().model_dump(), **change})
