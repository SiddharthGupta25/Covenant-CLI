"""Tests for storing and reloading run traces (#28)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from covenance.core.located_error import ConfigError
from covenance.core.run_manifest import RunManifest
from covenance.core.trace import MessageStep, ToolCallStep, Trace, TraceError, Usage
from covenance.services.trial_store import (
    allocate_run_id,
    load_manifest,
    load_trace,
    new_run_id,
    run_dir,
    save_manifest,
    save_trace,
)


def _trace() -> Trace:
    at = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    return Trace(
        started_at=at,
        steps=[
            MessageStep(step=1, role="user", content="héllo", at=at),
            ToolCallStep(step=2, tool="flights.search", args={"city": "Pune"}, result={"n": 3}),
        ],
        errors=[TraceError(kind="RuntimeError", message="boom", turn=1)],
        usage=Usage(input_tokens=5, output_tokens=7),
    )


def test_new_run_id_formats_utc_timestamp() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))

    assert new_run_id(datetime(2026, 12, 19, 15, 45, 9, tzinfo=ist)) == "20261219T101509Z"


def test_new_run_id_naive_datetime_raises() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        new_run_id(datetime(2026, 12, 19))


def test_save_trace_round_trips_through_load_trace(tmp_path: Path) -> None:
    trace = _trace()

    path = save_trace(tmp_path, "20261219T101500Z", "case-a--2", trace)

    assert path == run_dir(tmp_path, "20261219T101500Z") / "case-a--2.yaml"
    assert load_trace(path) == trace


def test_save_trace_empty_trace_round_trips(tmp_path: Path) -> None:
    path = save_trace(tmp_path, "r", "empty", Trace())

    assert load_trace(path) == Trace()


def test_save_trace_writes_version_first_with_lf_endings(tmp_path: Path) -> None:
    path = save_trace(tmp_path, "r", "c", _trace())

    raw = path.read_bytes()
    assert raw.startswith(b"version: 1\n")
    assert b"\r" not in raw


def test_save_trace_same_name_overwrites(tmp_path: Path) -> None:
    save_trace(tmp_path, "r", "c", _trace())
    path = save_trace(tmp_path, "r", "c", Trace())

    assert load_trace(path) == Trace()


def test_load_trace_missing_file_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="file not found"):
        load_trace(tmp_path / "nope.yaml")


def test_load_trace_missing_version_raises_config_error(tmp_path: Path) -> None:
    path = tmp_path / "t.yaml"
    path.write_text("steps: []\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="missing `version`"):
        load_trace(path)


def test_load_trace_invalid_step_raises_config_error(tmp_path: Path) -> None:
    path = tmp_path / "t.yaml"
    path.write_text("version: 1\nsteps:\n  - {step: 1, type: nonsense}\n", encoding="utf-8")

    with pytest.raises(ConfigError):
        load_trace(path)


def test_allocate_run_id_same_second_gets_a_new_folder_each_time(tmp_path: Path) -> None:
    now = datetime(2026, 12, 19, 10, 15, tzinfo=UTC)

    ids = [allocate_run_id(tmp_path, now) for _ in range(3)]

    assert ids == ["20261219T101500Z", "20261219T101500Z-2", "20261219T101500Z-3"]
    assert all(run_dir(tmp_path, i).is_dir() for i in ids)


def test_save_manifest_roundtrip_writes_version_first_with_lf(tmp_path: Path) -> None:
    manifest = RunManifest(
        run_id="20261220T100000Z", status="incomplete", runs_planned=3, runs_done=1
    )

    path = save_manifest(tmp_path, manifest)

    assert path == run_dir(tmp_path, "20261220T100000Z") / "run.yaml"
    raw = path.read_bytes()
    assert raw.startswith(b"version: 1\n") and b"\r" not in raw
    assert load_manifest(path) == manifest
    assert load_manifest(path).incomplete


def test_save_manifest_overwrites_the_earlier_status(tmp_path: Path) -> None:
    save_manifest(
        tmp_path, RunManifest(run_id="r1", status="incomplete", runs_planned=1, runs_done=0)
    )

    path = save_manifest(
        tmp_path, RunManifest(run_id="r1", status="complete", runs_planned=1, runs_done=1)
    )

    assert not load_manifest(path).incomplete


@pytest.mark.parametrize(
    "text",
    [
        "version: 1\nrun_id: r1\nstatus: done\nruns_planned: 1\nruns_done: 1\n",
        "version: 1\nrun_id: r1\nstatus: complete\nruns_planned: 1\nruns_done: 2\n",
        "version: 1\nrun_id: r1\nstatus: complete\nruns_planned: 1\n",
        "version: 2\nrun_id: r1\nstatus: complete\nruns_planned: 1\nruns_done: 1\n",
    ],
)
def test_load_manifest_invalid_file_is_a_config_error(tmp_path: Path, text: str) -> None:
    path = tmp_path / "run.yaml"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ConfigError):
        load_manifest(path)
