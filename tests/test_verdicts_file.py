"""Tests for the stored verdicts of one run: the file model and saving/loading it (#29)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from covenance.core.located_error import ConfigError
from covenance.core.verdict import VerdictStatus, broken, kept, undecided
from covenance.core.verdicts_file import VerdictsFile
from covenance.services.trial_store import load_verdicts, run_dir, save_verdicts


def _file(level: int = 3) -> VerdictsFile:
    return VerdictsFile.of(
        run_id="20261219T101500Z",
        case="refund-happy",
        connection_level=level,
        verdicts=[
            kept(promise="lookup-first", case="refund-happy", check="called_before", message="ok"),
            broken(
                promise="refund-once",
                case="refund-happy",
                check="max_calls",
                inputs={"tool": "issue_refund", "value": 1},
                step=5,
                message="too many",
            ),
            undecided(promise="polite", case="refund-happy", check="contains", message="no reply"),
        ],
        kinds={"lookup-first": "must", "refund-once": "must_never", "polite": "should"},
    )


def test_of_records_each_promises_kind() -> None:
    file = _file()

    assert [v.kind for v in file.verdicts] == ["must", "must_never", "should"]
    assert file.version == 1
    assert file.verdicts[1].status is VerdictStatus.BROKEN
    assert file.verdicts[1].step == 5


def test_of_missing_kind_is_a_value_error() -> None:
    with pytest.raises(ValueError, match="ghost"):
        VerdictsFile.of(
            run_id="r",
            case="c",
            connection_level=1,
            verdicts=[undecided(promise="ghost", case="c", check="x", message="m")],
            kinds={},
        )


@pytest.mark.parametrize("level", [0, 4])
def test_connection_level_outside_1_to_3_is_rejected(level: int) -> None:
    with pytest.raises(ValidationError):
        _file(level)


def test_a_verdict_for_another_case_is_rejected() -> None:
    with pytest.raises(ValidationError, match="case"):
        VerdictsFile.of(
            run_id="r",
            case="c-1",
            connection_level=1,
            verdicts=[undecided(promise="p", case="c-2", check="x", message="m")],
            kinds={"p": "must"},
        )


def test_save_then_load_round_trips(tmp_path: Path) -> None:
    file = _file()

    path = save_verdicts(tmp_path, file)

    assert path == run_dir(tmp_path, file.run_id) / "refund-happy.verdicts.yaml"
    assert load_verdicts(path) == file


def test_saved_file_is_lf_utf8_yaml_starting_with_version(tmp_path: Path) -> None:
    path = save_verdicts(tmp_path, _file())

    raw = path.read_bytes()
    assert b"\r" not in raw
    assert raw.decode("utf-8").startswith("version: 1\n")


def test_save_for_each_row_uses_the_case_run_id(tmp_path: Path) -> None:
    file = VerdictsFile.of(run_id="r1", case="search--2", connection_level=2, verdicts=[], kinds={})

    assert save_verdicts(tmp_path, file).name == "search--2.verdicts.yaml"


def test_load_missing_file_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="file not found"):
        load_verdicts(tmp_path / "nope.verdicts.yaml")


def test_load_undecided_with_a_step_raises_config_error(tmp_path: Path) -> None:
    path = save_verdicts(tmp_path, _file())
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "status: undecided", "status: undecided\n    step: 2"
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError):
        load_verdicts(path)


def test_load_unknown_key_raises_config_error(tmp_path: Path) -> None:
    path = save_verdicts(tmp_path, _file())
    path.write_text(path.read_text(encoding="utf-8") + "surprise: 1\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        load_verdicts(path)
