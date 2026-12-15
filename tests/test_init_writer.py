"""Unit tests for vowlatch.services.init_writer using real temp directories."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from vowlatch.core.exit_codes import EnvironmentFailure
from vowlatch.services.init_plan import Action
from vowlatch.services.init_templates import STATE_DIR, TEMPLATES
from vowlatch.services.init_writer import existing_paths, init_project


def _actions(root: Path) -> dict[str, Action]:
    return {p.path.relative_to(root).as_posix(): p.action for p in init_project(root)}


def test_init_project_fresh_directory_creates_everything(tmp_path: Path) -> None:
    result = _actions(tmp_path)

    assert set(result.values()) == {Action.CREATE}
    for name, content in TEMPLATES.items():
        assert (tmp_path / name).read_text(encoding="utf-8") == content
    assert (tmp_path / STATE_DIR).is_dir()


def test_init_project_missing_root_is_created(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b"

    init_project(target)

    assert (target / "vow.yaml").is_file()


def test_init_project_second_run_skips_all_and_changes_nothing(tmp_path: Path) -> None:
    init_project(tmp_path)
    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}

    result = _actions(tmp_path)

    assert set(result.values()) == {Action.SKIP}
    assert {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")} == before


def test_init_project_edited_file_keeps_edits(tmp_path: Path) -> None:
    init_project(tmp_path)
    (tmp_path / "charter.yaml").write_text("version: 1\nedited: true\n", encoding="utf-8")

    init_project(tmp_path)

    assert (tmp_path / "charter.yaml").read_text(encoding="utf-8") == "version: 1\nedited: true\n"


def test_init_project_partial_directory_creates_only_missing(tmp_path: Path) -> None:
    (tmp_path / "vow.yaml").write_text("mine", encoding="utf-8")

    result = _actions(tmp_path)

    assert result["vow.yaml"] is Action.SKIP
    assert result["gate.yaml"] is Action.CREATE
    assert (tmp_path / "vow.yaml").read_text(encoding="utf-8") == "mine"


def test_existing_paths_dangling_symlink_counts_as_existing(tmp_path: Path) -> None:
    (tmp_path / "vow.yaml").symlink_to(tmp_path / "nowhere")

    assert tmp_path / "vow.yaml" in existing_paths(tmp_path)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_init_project_read_only_directory_raises_environment_failure(tmp_path: Path) -> None:
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(EnvironmentFailure, match="cannot write"):
            init_project(tmp_path)
    finally:
        tmp_path.chmod(0o700)
