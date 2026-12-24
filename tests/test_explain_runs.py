"""Tests for finding stored runs for `vow explain` (#42, B.1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from covenance.core.exit_codes import ExitCode, UsageError
from covenance.core.located_error import ConfigError
from covenance.core.run_manifest import RunManifest, RunStatus
from covenance.services.explain_runs import find_run, list_run_ids
from covenance.services.trial_store import MANIFEST_FILE, run_dir, save_manifest

STAMP = "20261221T101500Z"


def _store(project: Path, run_id: str, status: RunStatus = "complete") -> None:
    save_manifest(project, RunManifest(run_id=run_id, status=status, runs_planned=1, runs_done=1))


def test_list_run_ids_same_second_suffixes_order_numerically(tmp_path: Path) -> None:
    ids = [STAMP] + [f"{STAMP}-{n}" for n in range(2, 12)]
    for run_id in ids:
        _store(tmp_path, run_id)

    found = list_run_ids(tmp_path)

    assert found == list(reversed(ids))


def test_list_run_ids_later_second_beats_higher_suffix(tmp_path: Path) -> None:
    _store(tmp_path, f"{STAMP}-10")
    _store(tmp_path, "20261221T101501Z")

    assert list_run_ids(tmp_path)[0] == "20261221T101501Z"


@pytest.mark.parametrize(
    "name",
    ["latest", f"{STAMP}-0", f"{STAMP}-", f"{STAMP}.bak", "20261221T101500", "2026-12-21"],
)
def test_list_run_ids_other_folder_names_are_ignored(tmp_path: Path, name: str) -> None:
    run_dir(tmp_path, name).mkdir(parents=True)

    assert list_run_ids(tmp_path) == []


def test_list_run_ids_file_named_like_a_run_is_ignored(tmp_path: Path) -> None:
    path = run_dir(tmp_path, STAMP)
    path.parent.mkdir(parents=True)
    path.write_text("", encoding="utf-8")

    assert list_run_ids(tmp_path) == []


def test_find_run_default_returns_latest_run(tmp_path: Path) -> None:
    _store(tmp_path, f"{STAMP}-2")
    _store(tmp_path, f"{STAMP}-10")

    run = find_run(tmp_path)

    assert run.run_id == f"{STAMP}-10"
    assert run.directory == run_dir(tmp_path, f"{STAMP}-10")
    assert not run.incomplete


def test_find_run_with_run_id_returns_that_run(tmp_path: Path) -> None:
    _store(tmp_path, STAMP)
    _store(tmp_path, f"{STAMP}-2")

    assert find_run(tmp_path, STAMP).run_id == STAMP


def test_find_run_incomplete_manifest_is_flagged(tmp_path: Path) -> None:
    _store(tmp_path, STAMP, status="incomplete")

    assert find_run(tmp_path).incomplete


def test_find_run_without_manifest_is_incomplete(tmp_path: Path) -> None:
    run_dir(tmp_path, STAMP).mkdir(parents=True)

    assert find_run(tmp_path).incomplete


@pytest.mark.parametrize("create_folder", [False, True])
def test_find_run_no_runs_raises_usage_error(tmp_path: Path, create_folder: bool) -> None:
    if create_folder:
        run_dir(tmp_path, STAMP).parent.mkdir(parents=True)

    with pytest.raises(UsageError, match="No stored runs") as error:
        find_run(tmp_path)

    assert error.value.exit_code == ExitCode.USAGE_ERROR


@pytest.mark.parametrize("run_id", ["20200101T000000Z", "..", "", f"../runs/{STAMP}"])
def test_find_run_unknown_run_id_raises_usage_error(tmp_path: Path, run_id: str) -> None:
    _store(tmp_path, STAMP)

    with pytest.raises(UsageError, match="Unknown run id"):
        find_run(tmp_path, run_id)


@pytest.mark.parametrize(
    "content",
    ["version: 1\nrun_id: [\n", "version: 99\n", "version: 1\nrun_id: x\nstatus: done\n", ""],
)
def test_find_run_bad_manifest_raises_config_error(tmp_path: Path, content: str) -> None:
    run_dir(tmp_path, STAMP).mkdir(parents=True)
    (run_dir(tmp_path, STAMP) / MANIFEST_FILE).write_text(content, encoding="utf-8")

    with pytest.raises(ConfigError) as error:
        find_run(tmp_path)

    assert error.value.exit_code == ExitCode.USAGE_ERROR
